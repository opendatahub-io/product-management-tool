#!/usr/bin/env python3
"""
Basic end-to-end regression tests for product onboarding script.

Tests that KRD and pipelinerun generation produces consistent output
for both full-container and disk-image pipeline types.
"""

import filecmp
import os
import shutil

# Import the functions we want to test
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import from config.py and onboard-product.py
# Import from onboard-product.py (need to use importlib for dash in filename)
import importlib.util

from ruamel.yaml import YAML

from config import Config

spec = importlib.util.spec_from_file_location(
    "onboard_product",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "onboard-product.py"),
)
onboard_product = importlib.util.module_from_spec(spec)
spec.loader.exec_module(onboard_product)

# Import the functions we need
render_krd_templates = onboard_product.render_krd_templates
render_pipelinerun_templates = onboard_product.render_pipelinerun_templates
render_developer_portal_templates = onboard_product.render_developer_portal_templates

# Initialize YAML parser
yaml = YAML()
yaml.indent(mapping=2, sequence=4, offset=2)
yaml.explicit_start = True
yaml.width = 4096


class TestGeneration:
    """Test generation of KRD and pipelinerun resources."""

    def setup_method(self):
        """Set up test environment with temporary directories."""
        self.test_dir = Path(__file__).parent
        self.temp_dir = Path(tempfile.mkdtemp())
        self.temp_krd = self.temp_dir / "krd"
        self.temp_pipelinerun = self.temp_dir / "pipelinerun"
        self.temp_krd.mkdir()
        self.temp_pipelinerun.mkdir()

    def teardown_method(self):
        """Clean up temporary directories."""
        shutil.rmtree(self.temp_dir)

    def compare_directories(self, expected_dir, actual_dir, ignore_files=None):
        """
        Recursively compare two directory trees.

        Args:
            expected_dir (Path): Expected output directory
            actual_dir (Path): Actual generated directory
            ignore_files (set): Files to ignore during comparison

        Returns:
            list: List of differences found
        """
        if ignore_files is None:
            ignore_files = set()

        differences = []

        if not actual_dir.exists():
            differences.append(f"Missing directory: {actual_dir}")
            return differences

        # Compare directory structure
        expected_files = set()
        actual_files = set()

        for root, _dirs, files in os.walk(expected_dir):
            for file in files:
                if file not in ignore_files:
                    rel_path = Path(root).relative_to(expected_dir) / file
                    expected_files.add(rel_path)

        for root, _dirs, files in os.walk(actual_dir):
            for file in files:
                if file not in ignore_files:
                    rel_path = Path(root).relative_to(actual_dir) / file
                    actual_files.add(rel_path)

        # Check for missing files
        missing_files = expected_files - actual_files
        for missing in missing_files:
            differences.append(f"Missing file: {missing}")

        # Check for extra files
        extra_files = actual_files - expected_files
        for extra in extra_files:
            differences.append(f"Extra file: {extra}")

        # Compare file contents
        for file_path in expected_files.intersection(actual_files):
            expected_file = expected_dir / file_path
            actual_file = actual_dir / file_path

            if not filecmp.cmp(expected_file, actual_file, shallow=False):
                differences.append(f"Content differs: {file_path}")

                # Show first few lines of difference for debugging
                try:
                    with open(expected_file) as f:
                        expected_content = f.read()[:500]
                    with open(actual_file) as f:
                        actual_content = f.read()[:500]
                    differences.append(f"  Expected preview: {expected_content}")
                    differences.append(f"  Actual preview: {actual_content}")
                except Exception:
                    # If files are binary or can't be read, just note the difference
                    pass

        return differences

    @pytest.mark.parametrize("pipeline_type", ["full-container", "disk-image", "marketplace"])
    def test_krd_generation(self, pipeline_type):
        """Test KRD resource generation for both pipeline types."""
        config_file = self.test_dir / f"configs/test-{pipeline_type}.yaml"
        expected_dir = self.test_dir / f"expected/{pipeline_type}/krd"

        # Load configuration using new Config system
        config = Config()

        # Load product data from YAML
        with open(config_file) as f:
            data = yaml.load(f)

        # Generate KRD resources (using temp directory for output)
        render_krd_templates(
            data,
            str(config["krd_template_dir"]),
            str(self.temp_krd),
            config["cluster"],
            recreate=False,
        )

        # Compare generated output with expected
        differences = self.compare_directories(expected_dir, self.temp_krd)

        if differences:
            pytest.fail(
                f"KRD generation differences for {pipeline_type}:\\n" + "\\n".join(differences)
            )

    @pytest.mark.parametrize("pipeline_type", ["full-container", "disk-image", "marketplace"])
    def test_pipelinerun_generation(self, pipeline_type):
        """Test pipelinerun generation for both pipeline types."""
        config_file = self.test_dir / f"configs/test-{pipeline_type}.yaml"
        expected_dir = self.test_dir / f"expected/{pipeline_type}/pipelinerun"

        # Load configuration using new Config system
        config = Config()

        # Load product data from YAML
        with open(config_file) as f:
            data = yaml.load(f)

        # Generate pipelinerun resources (using temp directory for output)
        render_pipelinerun_templates(
            data, str(config["pipelinerun_template_dir"]), str(self.temp_pipelinerun)
        )

        # Compare generated output with expected
        differences = self.compare_directories(expected_dir, self.temp_pipelinerun)

        if differences:
            pytest.fail(
                f"Pipelinerun generation differences for {pipeline_type}:\\n"
                + "\\n".join(differences)
            )

    def test_build_only_product_no_releaseplans_dir(self):
        """Build-only products (no release plans) generate no releaseplans
        directory and no dangling reference in the version kustomization."""
        config_file = self.test_dir / "configs/test-build-only-container.yaml"
        config = Config()

        with open(config_file) as f:
            data = yaml.load(f)

        render_krd_templates(
            data,
            str(config["krd_template_dir"]),
            str(self.temp_krd),
            config["cluster"],
            recreate=False,
        )

        version_dir = (
            self.temp_krd
            / "tenants-config"
            / "cluster"
            / config["cluster"]
            / "tenants"
            / "test-tenant"
            / "test-build-only"
            / "main"
        )
        assert (version_dir / "components/test-build-only-comp.yaml").exists()
        assert not (version_dir / "releaseplans").exists()

        kustomization = yaml.load((version_dir / "kustomization.yaml").read_text())
        assert "releaseplans" not in kustomization.get("resources", [])

    def test_nudges_are_merged_per_tenant_across_full_and_partial_runs(self):
        config = Config()
        repo = "https://github.com/test-org/test-repo"
        source = {
            "name": "source",
            "url": repo,
            "component": {"build_nudge_enabled": True, "build_nudges_ref": ["target", "target"]},
        }
        upstream = {
            "application": "upstream",
            "tenant": "test-tenant",
            "branch": "release-1.0",
            "components": {"items": [source]},
        }
        downstream = {
            "application": "downstream",
            "tenant": "test-tenant",
            "branch": "release-1.0",
            "components": {"items": [{"name": "target", "url": repo}]},
        }
        main = {
            **upstream,
            "branch": "main",
            "components": {"items": [source, {"name": "target", "url": repo}]},
        }

        def render(definitions, recreate=False):
            render_krd_templates(
                {"definitions": definitions},
                str(config["krd_template_dir"]),
                str(self.temp_krd),
                config["cluster"],
                recreate=recreate,
            )

        tenant_dir = (
            self.temp_krd / "tenants-config/cluster" / config["cluster"] / "tenants/test-tenant"
        )
        nudge_path = tenant_dir / "nudge-config.yaml"

        def pairs():
            manifest = yaml.load(nudge_path.read_text())
            assert manifest["apiVersion"] == "konflux-ci.dev/v1beta2"
            return [
                (edge["from"]["component"], edge["to"]["component"])
                for edge in manifest["spec"]["nudges"]
            ]

        render([upstream, downstream, main])
        assert pairs() == [("source", "target"), ("source-release-1-0", "target-release-1-0")]
        kustomization = yaml.load((tenant_dir / "kustomization.yaml").read_text())
        assert "nudge-config.yaml" in kustomization["resources"]
        component = yaml.load((tenant_dir / "upstream/main/components/source.yaml").read_text())
        assert "build-nudges-ref" not in component["spec"]
        annotations = component["metadata"]["annotations"]
        assert annotations["build.appstudio.openshift.io/build-nudge-simple-branch"] == "true"

        original = nudge_path.read_text()
        render([upstream])
        assert nudge_path.read_text() == original

        render(
            [{**main, "components": {"items": [{"name": "source", "url": repo}]}}], recreate=True
        )
        assert pairs() == [("source-release-1-0", "target-release-1-0")]

    @pytest.mark.parametrize(
        ("common_value", "component_value", "expected"),
        [
            (True, None, "true"),
            (True, False, None),
            (False, True, "true"),
            (None, None, None),
        ],
    )
    def test_imagerepository_skip_repository_deletion(
        self, common_value, component_value, expected
    ):
        """The component setting controls the ImageRepository preservation annotation."""
        component = {
            "name": "test-component",
            "url": "https://github.com/test-org/test-repo",
        }
        if component_value is not None:
            component["skip_repository_deletion"] = component_value

        common = {}
        if common_value is not None:
            common["skip_repository_deletion"] = common_value

        data = {
            "definitions": [
                {
                    "application": "test-product",
                    "tenant": "test-tenant",
                    "branch": "main",
                    "components": {"common": common, "items": [component]},
                }
            ]
        }
        config = Config()
        render_krd_templates(
            data,
            str(config["krd_template_dir"]),
            str(self.temp_krd),
            config["cluster"],
        )

        imagerepository = next(
            path
            for path in (self.temp_krd / "tenants-config").rglob("imagerepositories/*.yaml")
            if path.name != "kustomization.yaml"
        )
        with imagerepository.open() as stream:
            document = yaml.load(stream)
        annotations = document["metadata"].get("annotations", {})
        assert (
            annotations.get("image-controller.appstudio.redhat.com/skip-repository-deletion")
            == expected
        )

    def test_build_only_regeneration_removes_stale_releaseplans_ref(self):
        """Regenerating over output whose version kustomization lists
        releaseplans without the directory (git drops empty dirs) removes
        the stale reference instead of preserving it in the merge."""
        config_file = self.test_dir / "configs/test-build-only-container.yaml"
        config = Config()

        with open(config_file) as f:
            data = yaml.load(f)

        version_dir = (
            self.temp_krd
            / "tenants-config"
            / "cluster"
            / config["cluster"]
            / "tenants"
            / "test-tenant"
            / "test-build-only"
            / "main"
        )
        version_dir.mkdir(parents=True)
        # Simulate output from a previous run: releaseplans listed, but the
        # directory itself was never committed (git drops empty dirs).
        (version_dir / "kustomization.yaml").write_text(
            "apiVersion: kustomize.config.k8s.io/v1beta1\n"
            "kind: Kustomization\n"
            "namespace: test-tenant\n"
            "resources:\n"
            "  - applications\n"
            "  - components\n"
            "  - imagerepositories\n"
            "  - releaseplans\n"
        )

        render_krd_templates(
            data,
            str(config["krd_template_dir"]),
            str(self.temp_krd),
            config["cluster"],
            recreate=False,
        )

        kustomization = yaml.load((version_dir / "kustomization.yaml").read_text())
        resources = kustomization.get("resources", [])
        assert "releaseplans" not in resources
        assert "applications" in resources
        assert "components" in resources
        assert "imagerepositories" in resources

    def test_build_only_regeneration_empty_dir_and_remote_ref(self):
        """An empty leftover releaseplans directory is pruned (git would
        not retain it, so keeping the entry dangles after commit), while
        remote resource entries are preserved (they cannot be verified
        locally)."""
        config_file = self.test_dir / "configs/test-build-only-container.yaml"
        config = Config()

        with open(config_file) as f:
            data = yaml.load(f)

        version_dir = (
            self.temp_krd
            / "tenants-config"
            / "cluster"
            / config["cluster"]
            / "tenants"
            / "test-tenant"
            / "test-build-only"
            / "main"
        )
        version_dir.mkdir(parents=True)
        # Empty releaseplans directory left by an earlier run.
        (version_dir / "releaseplans").mkdir()
        (version_dir / "kustomization.yaml").write_text(
            "apiVersion: kustomize.config.k8s.io/v1beta1\n"
            "kind: Kustomization\n"
            "namespace: test-tenant\n"
            "resources:\n"
            "  - applications\n"
            "  - components\n"
            "  - imagerepositories\n"
            "  - releaseplans\n"
            "  - missing-file.yaml\n"
            "  - https://example.com/kustomization/base\n"
            "  - git@github.com:test-org/test-repo//base?ref=main\n"
            "  - github.com/test-org/test-repo/base\n"
        )

        render_krd_templates(
            data,
            str(config["krd_template_dir"]),
            str(self.temp_krd),
            config["cluster"],
            recreate=False,
        )

        kustomization = yaml.load((version_dir / "kustomization.yaml").read_text())
        resources = kustomization.get("resources", [])
        assert "releaseplans" not in resources
        assert "missing-file.yaml" not in resources
        assert "https://example.com/kustomization/base" in resources
        assert "git@github.com:test-org/test-repo//base?ref=main" in resources
        assert "github.com/test-org/test-repo/base" in resources
        assert "applications" in resources

    def test_variant_filtered_step_resources(self):
        """Only matching variants receive step-level task resource overrides."""
        repo_dir = self.temp_dir / "component-repo"
        repo_dir.mkdir()
        task_run_specs = [
            {"task_name": "build-container", "memory": "8Gi"},
            {"task_name": "prefetch-dependencies", "memory": "4Gi"},
            {
                "task_name": "prefetch-dependencies",
                "variants": ["cuda"],
                "step_specs": [
                    {
                        "name": "prefetch-dependencies",
                        "compute_resources": {
                            "limits": {"cpu": "1", "memory": "8Gi"},
                            "requests": {"cpu": "1", "memory": "8Gi"},
                        },
                    }
                ],
            },
        ]
        data = {
            "definitions": [
                {
                    "application": "test-base-images",
                    "tenant": "test-tenant",
                    "branch": "main",
                    "components": {
                        "common": {
                            "pipelinerun": {
                                "pipeline": "full-container",
                                "task_run_specs": task_run_specs,
                            }
                        },
                        "items": [
                            {
                                "name": "cuda-image",
                                "url": "https://gitlab.com/test-org/test-repo",
                                "local_repo_path": str(repo_dir),
                                "stage_repository": "quay.io/test-org/cuda-image",
                                "dockerfile": "Containerfile.cuda",
                                "pipelinerun": [
                                    {"build_args_file": "cuda.conf", "variant": "cuda"}
                                ],
                            },
                            {
                                "name": "cpu-image",
                                "url": "https://gitlab.com/test-org/test-repo",
                                "local_repo_path": str(repo_dir),
                                "stage_repository": "quay.io/test-org/cpu-image",
                                "dockerfile": "Containerfile.cpu",
                                "pipelinerun": [{"build_args_file": "cpu.conf", "variant": "cpu"}],
                            },
                        ],
                    },
                }
            ]
        }

        render_pipelinerun_templates(
            data,
            str(self.test_dir.parent / "templates/pipelinerun"),
            str(self.temp_pipelinerun),
        )

        cuda_pr = yaml.load((repo_dir / ".tekton/cuda-image-on-push.yaml").read_text())
        cpu_pr = yaml.load((repo_dir / ".tekton/cpu-image-on-push.yaml").read_text())
        cuda_specs = cuda_pr["spec"]["taskRunSpecs"]
        cpu_specs = cpu_pr["spec"]["taskRunSpecs"]

        assert [spec["pipelineTaskName"] for spec in cuda_specs] == [
            "build-container",
            "prefetch-dependencies",
        ]
        assert len(cuda_specs) == len({spec["pipelineTaskName"] for spec in cuda_specs})
        assert "computeResources" not in cuda_specs[1]
        assert cuda_specs[1]["stepSpecs"][0]["computeResources"] == {
            "limits": {"cpu": "1", "memory": "8Gi"},
            "requests": {"cpu": "1", "memory": "8Gi"},
        }
        assert [spec["pipelineTaskName"] for spec in cpu_specs] == [
            "build-container",
            "prefetch-dependencies",
        ]
        assert len(cpu_specs) == len({spec["pipelineTaskName"] for spec in cpu_specs})
        assert cpu_specs[1]["computeResources"] == {
            "limits": {"memory": "4Gi"},
            "requests": {"memory": "4Gi"},
        }

    @pytest.mark.parametrize(
        "workspaces",
        [
            [],
            [
                {"name": "netrc", "secret_name": "rhaiis-private-netrc"},
                {"name": "true", "secret_name": "null"},
            ],
        ],
    )
    def test_pipelinerun_secret_workspaces(self, workspaces):
        """Append typed secret bindings after git-auth in both event pipelines."""
        data = yaml.load(self.test_dir / "configs/test-full-container.yaml")
        definition = data["definitions"][0]
        definition["branch"] = "main"
        component = definition["components"]["items"][1]
        definition["components"]["items"] = [component]
        repo_dir = self.temp_dir / "component-repo"
        component["local_repo_path"] = str(repo_dir)
        component["pipelinerun"][0]["workspaces"] = workspaces

        render_pipelinerun_templates(
            data,
            str(self.test_dir.parent / "templates/pipelinerun"),
            str(self.temp_pipelinerun),
        )

        for event in ["pull-request", "push"]:
            pr = yaml.load(repo_dir / f".tekton/{component['name']}-on-{event}.yaml")
            assert pr["spec"]["workspaces"] == [
                {"name": "git-auth", "secret": {"secretName": "{{ git_auth_secret }}"}},
                *[
                    {"name": binding["name"], "secret": {"secretName": binding["secret_name"]}}
                    for binding in workspaces
                ],
            ]

    @pytest.mark.parametrize("image_expires_after_push", ["", "1w"])
    def test_image_expires_after_on_push(self, image_expires_after_push):
        """Push pipelines emit image-expires-after only when configured; pull keeps its default."""
        data = yaml.load(self.test_dir / "configs/test-full-container.yaml")
        definition = data["definitions"][0]
        definition["branch"] = "main"
        component = definition["components"]["items"][1]
        definition["components"]["items"] = [component]
        repo_dir = self.temp_dir / "component-repo"
        component["local_repo_path"] = str(repo_dir)
        if image_expires_after_push:
            component["pipelinerun"][0]["image_expires_after_push"] = image_expires_after_push

        render_pipelinerun_templates(
            data,
            str(self.test_dir.parent / "templates/pipelinerun"),
            str(self.temp_pipelinerun),
        )

        def params(event):
            pr = yaml.load(repo_dir / f".tekton/{component['name']}-on-{event}.yaml")
            return {param["name"]: param["value"] for param in pr["spec"]["params"]}

        assert params("pull-request")["image-expires-after"] == "5d"
        if image_expires_after_push:
            assert params("push")["image-expires-after"] == image_expires_after_push
        else:
            assert "image-expires-after" not in params("push")

    @pytest.mark.parametrize(
        ("account_flag_yaml", "uses_component_account", "optional"),
        [
            ("[true]", True, True),
            ("[false]", False, True),
            ("[true]", True, False),
            ("[&sa true]", True, True),
            ("[&sa false, *sa]", False, True),
        ],
    )
    def test_its_konflux_data_component_service_account(
        self, account_flag_yaml, uses_component_account, optional
    ):
        """The opt-in renders independently of the optional flag."""
        data = yaml.load(self.test_dir / "configs/test-full-container.yaml")
        definition = data["definitions"][0]
        definition["branch"] = "main"
        base_component = definition["components"]["items"][1]
        component_names = [
            "base-image-cpu-torch2-15",
            "base-image-cuda-13-0",
            "base-image-rocm-7-14",
        ]
        definition["components"]["items"] = [
            {**base_component, "name": name} for name in component_names
        ]
        definition["integration_test_scenarios"] = [
            {
                "template": "its-konflux-data",
                "name": "check-roxctl-cves",
                "optional": optional,
                "components": component_names,
                "path_in_repo": "pipelines/check-roxctl-cves-advisory-its.yaml",
                "component_service_account": yaml.load(account_flag_yaml)[-1],
                "params": [{"name": "enforce", "value": "true"}],
            }
        ]

        render_krd_templates(data, str(self.test_dir.parent / "templates/KRD"), str(self.temp_krd))

        its = yaml.load(
            self.temp_krd
            / "tenants-config/cluster/stone-prod-p02/tenants/test-tenant"
            / "test-full-container/main/integrationtests"
            / "test-full-container-check-roxctl-cves.yaml"
        )
        metadata = its["metadata"]
        assert metadata.get("labels", {}).get("test.appstudio.openshift.io/optional") == (
            "true" if optional else None
        )
        if uses_component_account:
            assert metadata["annotations"] == {
                "test.appstudio.openshift.io/component-service-account": "true"
            }
        else:
            assert "annotations" not in metadata
        assert [context["name"] for context in its["spec"]["contexts"]] == [
            f"component_{name}" for name in component_names
        ]
        assert its["spec"]["params"] == [{"name": "enforce", "value": "true"}]
        resolver_ref = its["spec"]["resolverRef"]
        assert resolver_ref["resolver"] == "git"
        assert resolver_ref["resourceKind"] == "pipeline"
        assert {param["name"]: param["value"] for param in resolver_ref["params"]} == {
            "url": "https://github.com/red-hat-data-services/aipcc-konflux-data.git",
            "revision": "main",
            "pathInRepo": "pipelines/check-roxctl-cves-advisory-its.yaml",
        }

    @pytest.mark.parametrize("template", ["its-konflux-data", "./its-konflux-data"])
    @pytest.mark.parametrize("invalid_value", ["true", 1])
    def test_its_konflux_data_rejects_non_boolean_component_service_account(
        self, template, invalid_value
    ):
        """Reject strings and integers instead of opting in by truthiness."""
        data = yaml.load(self.test_dir / "configs/test-full-container.yaml")
        data["definitions"][0]["integration_test_scenarios"] = [
            {
                "template": template,
                "name": "check-roxctl-cves",
                "path_in_repo": "pipelines/check-roxctl-cves-advisory-its.yaml",
                "component_service_account": invalid_value,
            }
        ]
        with pytest.raises(ValueError, match=f"component_service_account {invalid_value!r}"):
            render_krd_templates(
                data, str(self.test_dir.parent / "templates/KRD"), str(self.temp_krd)
            )

    def test_other_its_templates_pass_component_service_account_through(self):
        """Only the builtin konflux-data template constrains component_service_account."""
        data = yaml.load(self.test_dir / "configs/test-full-container.yaml")
        data["definitions"][0]["integration_test_scenarios"] = [
            {
                "template": "its-ecp",
                "name": "check-stage-ecp",
                "path_in_repo": "pipelines/enterprise-contract/0.1/enterprise-contract.yaml",
                "component_service_account": "true",
            }
        ]

        render_krd_templates(data, str(self.test_dir.parent / "templates/KRD"), str(self.temp_krd))

        its = yaml.load(
            self.temp_krd
            / "tenants-config/cluster/stone-prod-p02/tenants/test-tenant"
            / "test-full-container/test-branch-1-0/integrationtests"
            / "test-full-container-test-branch-1-0-check-stage-ecp.yaml"
        )
        assert "annotations" not in its["metadata"]

    @pytest.mark.parametrize("pipeline_type", ["full-container", "disk-image", "marketplace"])
    def test_end_to_end_generation(self, pipeline_type):
        """Test complete end-to-end generation (both KRD and pipelinerun)."""
        config_file = self.test_dir / f"configs/test-{pipeline_type}.yaml"
        expected_krd_dir = self.test_dir / f"expected/{pipeline_type}/krd"
        expected_pipelinerun_dir = self.test_dir / f"expected/{pipeline_type}/pipelinerun"

        # Load configuration using new Config system
        config = Config()

        # Load product data from YAML
        with open(config_file) as f:
            data = yaml.load(f)

        # Generate both KRD and pipelinerun resources
        render_krd_templates(
            data,
            str(config["krd_template_dir"]),
            str(self.temp_krd),
            config["cluster"],
            recreate=False,
        )

        render_pipelinerun_templates(
            data, str(config["pipelinerun_template_dir"]), str(self.temp_pipelinerun)
        )

        # Compare both outputs
        krd_differences = self.compare_directories(expected_krd_dir, self.temp_krd)
        pipelinerun_differences = self.compare_directories(
            expected_pipelinerun_dir, self.temp_pipelinerun
        )

        all_differences = []
        if krd_differences:
            all_differences.extend([f"KRD: {diff}" for diff in krd_differences])
        if pipelinerun_differences:
            all_differences.extend([f"Pipelinerun: {diff}" for diff in pipelinerun_differences])

        if all_differences:
            pytest.fail(
                f"End-to-end generation differences for {pipeline_type}:\\n"
                + "\\n".join(all_differences)
            )


class TestMultiConfig:
    """Test multi-config processing with glob patterns and --config-dir."""

    def setup_method(self):
        """Set up test environment with temporary directories."""
        self.test_dir = Path(__file__).parent
        self.temp_dir = Path(tempfile.mkdtemp())
        self.temp_krd = self.temp_dir / "krd"
        self.temp_krd.mkdir()

    def teardown_method(self):
        """Clean up temporary directories."""
        shutil.rmtree(self.temp_dir)

    def test_collect_config_files_glob_pattern(self):
        """Test collecting config files using glob pattern."""
        from pathlib import Path

        # Import collect_config_files from onboard-product.py
        config_files = onboard_product.collect_config_files(["tests/configs/test-*.yaml"], None)

        # Should find test-full-container.yaml, test-disk-image.yaml, test-developer-portal.yaml,
        # test-marketplace.yaml, test-stage-only-container.yaml, and test-build-only-container.yaml
        assert len(config_files) == 6
        assert all(isinstance(cf, Path) for cf in config_files)
        assert any("test-full-container.yaml" in str(cf) for cf in config_files)
        assert any("test-disk-image.yaml" in str(cf) for cf in config_files)
        assert any("test-developer-portal.yaml" in str(cf) for cf in config_files)
        assert any("test-marketplace.yaml" in str(cf) for cf in config_files)
        assert any("test-stage-only-container.yaml" in str(cf) for cf in config_files)
        assert any("test-build-only-container.yaml" in str(cf) for cf in config_files)

    def test_collect_config_files_config_dir(self):
        """Test collecting config files using --config-dir."""
        from pathlib import Path

        config_dir = self.test_dir / "configs/multi-config-test"
        config_files = onboard_product.collect_config_files(None, config_dir)

        # Should find all 3 config files in multi-config-test directory
        assert len(config_files) == 3
        assert all(isinstance(cf, Path) for cf in config_files)
        assert all(cf.suffix == ".yaml" for cf in config_files)

    def test_collect_config_files_combined(self):
        """Test combining --config glob pattern and --config-dir."""
        from pathlib import Path

        config_dir = self.test_dir / "configs/multi-config-test"
        config_files = onboard_product.collect_config_files(
            ["tests/configs/test-full-container.yaml"], config_dir
        )

        # Should find test-full-container.yaml + all 3 from multi-config-test
        assert len(config_files) == 4
        assert all(isinstance(cf, Path) for cf in config_files)

    def test_collect_config_files_no_duplicates(self):
        """Test that duplicate paths are removed."""

        config_dir = self.test_dir / "configs/multi-config-test"
        # Specify a file both as --config and it's in --config-dir
        config_files = onboard_product.collect_config_files(
            ["tests/configs/multi-config-test/config1.yaml"], config_dir
        )

        # Should only appear once
        assert len(config_files) == 3  # config1, config2, config3 (no duplicates)

    def test_collect_config_files_error_no_configs(self):
        """Test error when no configs are found."""
        with pytest.raises(ValueError, match="No config files found"):
            onboard_product.collect_config_files(["nonexistent/*.yaml"], None)

    def test_collect_config_files_error_bad_directory(self):
        """Test error when directory doesn't exist."""
        from pathlib import Path

        bad_dir = Path("/nonexistent/directory")
        with pytest.raises(ValueError, match="Config directory does not exist"):
            onboard_product.collect_config_files(None, bad_dir)

    def test_collect_config_files_excludes_hidden(self):
        """Test that hidden/backup/temp files are excluded from directory scan."""
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "valid.yaml").write_text("a: 1")
            (tmp_path / ".hidden.yaml").write_text("h: 1")
            (tmp_path / "_backup.yaml").write_text("b: 1")
            (tmp_path / "~temp.yaml").write_text("t: 1")
            result = onboard_product.collect_config_files(None, tmp_path)
            names = [p.name for p in result]
            assert names == ["valid.yaml"]

    def test_multi_config_krd_generation(self):
        """Test KRD generation with multiple configs."""
        config_dir = self.test_dir / "configs/multi-config-test"
        config = Config()

        # Collect configs using our helper function
        config_files = onboard_product.collect_config_files(None, config_dir)

        # Load and merge all definitions
        all_definitions = []
        for config_file in config_files:
            with open(config_file) as f:
                data = yaml.load(f)
                all_definitions.extend(data.get("definitions", []))

        merged_data = {"definitions": all_definitions}

        # Generate KRD resources
        render_krd_templates(
            merged_data,
            str(config["krd_template_dir"]),
            str(self.temp_krd),
            config["cluster"],
            recreate=False,
        )

        # Verify all 3 applications were processed
        tenants_dir = self.temp_krd / "tenants-config/cluster/stone-prod-p02/tenants"

        # Check multi-test-tenant (2 apps: app1 and app2)
        multi_test_tenant = tenants_dir / "multi-test-tenant"
        assert multi_test_tenant.exists()
        assert (multi_test_tenant / "multi-test-app1/main").exists()
        assert (multi_test_tenant / "multi-test-app2/main").exists()

        # Check another-tenant (1 app: app3)
        another_tenant = tenants_dir / "another-tenant"
        assert another_tenant.exists()
        assert (another_tenant / "multi-test-app3/v1-0").exists()


class TestDeveloperPortal:
    """Test developer portal version file generation."""

    def setup_method(self):
        self.test_dir = Path(__file__).parent
        self.temp_dir = Path(tempfile.mkdtemp())
        self.temp_krd = self.temp_dir / "krd"
        self.temp_krd.mkdir()
        self.config_file = self.test_dir / "configs/test-developer-portal.yaml"
        self.expected_dir = self.test_dir / "expected/developer-portal"
        self.config = Config()

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)

    def _load_config(self, config_file=None):
        with open(config_file or self.config_file) as f:
            return yaml.load(f)

    def compare_directories(self, expected_dir, actual_dir):
        differences = []
        if not actual_dir.exists():
            differences.append(f"Missing directory: {actual_dir}")
            return differences

        expected_files = set()
        actual_files = set()

        for root, _dirs, files in os.walk(expected_dir):
            for file in files:
                rel_path = Path(root).relative_to(expected_dir) / file
                expected_files.add(rel_path)

        for root, _dirs, files in os.walk(actual_dir):
            for file in files:
                rel_path = Path(root).relative_to(actual_dir) / file
                actual_files.add(rel_path)

        for missing in expected_files - actual_files:
            differences.append(f"Missing file: {missing}")
        for extra in actual_files - expected_files:
            differences.append(f"Extra file: {extra}")

        for file_path in expected_files.intersection(actual_files):
            expected_file = expected_dir / file_path
            actual_file = actual_dir / file_path
            if not filecmp.cmp(expected_file, actual_file, shallow=False):
                differences.append(f"Content differs: {file_path}")
                try:
                    with open(expected_file) as f:
                        expected_content = f.read()[:500]
                    with open(actual_file) as f:
                        actual_content = f.read()[:500]
                    differences.append(f"  Expected: {expected_content}")
                    differences.append(f"  Actual:   {actual_content}")
                except Exception:
                    pass

        return differences

    def test_developer_portal_generation(self):
        """Generation output matches expected files for all products and versions."""
        data = self._load_config()
        render_developer_portal_templates(
            data, str(self.config["krd_template_dir"]), str(self.temp_krd)
        )
        differences = self.compare_directories(self.expected_dir, self.temp_krd)
        if differences:
            pytest.fail("Developer portal generation differences:\n" + "\n".join(differences))

    def test_developer_portal_empty_config(self):
        """Returns cleanly when developer_portal_versions is absent or empty."""
        render_developer_portal_templates(
            {}, str(self.config["krd_template_dir"]), str(self.temp_krd)
        )
        render_developer_portal_templates(
            {"developer_portal_versions": []},
            str(self.config["krd_template_dir"]),
            str(self.temp_krd),
        )
        # No files should have been created
        assert list(self.temp_krd.iterdir()) == []

    def test_developer_portal_missing_product_slug(self):
        """Raises ValueError when product_slug is missing."""
        data = {"developer_portal_versions": [{"versions": []}]}
        with pytest.raises(ValueError, match="missing required field 'product_slug'"):
            render_developer_portal_templates(
                data, str(self.config["krd_template_dir"]), str(self.temp_krd)
            )

    def test_developer_portal_invalid_product_slug(self):
        """Raises ValueError when product_slug contains path separators."""
        data = {"developer_portal_versions": [{"product_slug": "bad/slug", "versions": []}]}
        with pytest.raises(ValueError, match="must not contain path separators"):
            render_developer_portal_templates(
                data, str(self.config["krd_template_dir"]), str(self.temp_krd)
            )

    def test_developer_portal_missing_required_version_field(self):
        """Raises ValueError when a required version field is missing."""
        data = {
            "developer_portal_versions": [
                {
                    "product_slug": "test-product",
                    "versions": [
                        # missing 'ga', 'hidden', 'release_date'
                        {"version_name": "1.0"}
                    ],
                }
            ]
        }
        with pytest.raises(ValueError, match="missing required field"):
            render_developer_portal_templates(
                data, str(self.config["krd_template_dir"]), str(self.temp_krd)
            )

    def test_developer_portal_common_override(self):
        """Per-version fields override common fields."""
        data = {
            "developer_portal_versions": [
                {
                    "product_slug": "override-test",
                    "common": {"ga": True, "hidden": False, "tracking_disabled": False},
                    "versions": [
                        {
                            "version_name": "1.0",
                            "release_date": "2025-01-01",
                            "hidden": True,  # overrides common
                        }
                    ],
                }
            ]
        }
        render_developer_portal_templates(
            data, str(self.config["krd_template_dir"]), str(self.temp_krd)
        )
        output_file = self.temp_krd / "data/external/developer-portal/override-test/1.0.yaml"
        assert output_file.exists()
        content = output_file.read_text()
        assert "hidden: true" in content

    def test_developer_portal_recreate_removes_stale_files(self):
        """--recreate removes version files that are no longer in config."""
        # First run: generate two versions
        data_two_versions = {
            "developer_portal_versions": [
                {
                    "product_slug": "stale-test",
                    "versions": [
                        {
                            "version_name": "1.0",
                            "ga": True,
                            "hidden": False,
                            "release_date": "2025-01-01",
                        },
                        {
                            "version_name": "2.0",
                            "ga": True,
                            "hidden": False,
                            "release_date": "2025-06-01",
                        },
                    ],
                }
            ]
        }
        render_developer_portal_templates(
            data_two_versions, str(self.config["krd_template_dir"]), str(self.temp_krd)
        )
        product_dir = self.temp_krd / "data/external/developer-portal/stale-test"
        assert (product_dir / "1.0.yaml").exists()
        assert (product_dir / "2.0.yaml").exists()

        # Second run with recreate: only version 1.0 — 2.0 should be gone
        data_one_version = {
            "developer_portal_versions": [
                {
                    "product_slug": "stale-test",
                    "versions": [
                        {
                            "version_name": "1.0",
                            "ga": True,
                            "hidden": False,
                            "release_date": "2025-01-01",
                        },
                    ],
                }
            ]
        }
        render_developer_portal_templates(
            data_one_version,
            str(self.config["krd_template_dir"]),
            str(self.temp_krd),
            recreate=True,
        )
        assert (product_dir / "1.0.yaml").exists()
        assert not (product_dir / "2.0.yaml").exists()


class TestRPAValidation:
    """Unit tests for RPA validation, release_type detection, and per-RPA component overrides."""

    def setup_method(self):
        self.temp_dir = Path(tempfile.mkdtemp())
        self.temp_krd = self.temp_dir / "krd"
        self.temp_krd.mkdir()
        self.config = Config()

    def teardown_method(self):
        shutil.rmtree(self.temp_dir)

    def _make_data(
        self,
        components,
        rpas,
        branch="main",
        common=None,
        release_plan_extra=None,
        release_plans=None,
    ):
        comp_items = []
        for c in components:
            item = {
                "name": c["name"],
                "context": ".",
                "dockerfile": "Containerfile",
                "url": "https://gitlab.com/org/repo",
            }
            item.update(c)
            comp_items.append(item)

        rpa_config = {"rpas": rpas}
        if common:
            rpa_config["common"] = common

        if release_plans is None:
            release_plan_entry = {"name": rpas[0]["name"], "grace_period": 7, "autorelease": False}
            if release_plan_extra:
                release_plan_entry.update(release_plan_extra)
            release_plans = [release_plan_entry]

        return {
            "definitions": [
                {
                    "application": "test-app",
                    "tenant": "test-tenant",
                    "branch": branch,
                    "components": {"items": comp_items},
                    "release_plan": release_plans,
                    "release_plan_admission": rpa_config,
                }
            ]
        }

    def _render(self, data):
        render_krd_templates(
            data,
            str(self.config["krd_template_dir"]),
            str(self.temp_krd),
            self.config["cluster"],
            recreate=False,
        )

    def _read_rpa(self, name):
        rpa_dir = (
            self.temp_krd
            / "config"
            / f"{self.config['cluster']}.hjvn.p1"
            / "product"
            / "ReleasePlanAdmission"
            / "test"
        )
        rpa_file = rpa_dir / f"{name}.yaml"
        assert rpa_file.exists(), f"RPA file not found: {rpa_file}"
        with open(rpa_file) as f:
            return yaml.load(f)

    def _read_release_plan(self, name, branch="main"):
        rp_dir = (
            self.temp_krd
            / "tenants-config"
            / "cluster"
            / self.config["cluster"]
            / "tenants"
            / "test-tenant"
            / "test-app"
            / branch
            / "releaseplans"
        )
        rp_file = rp_dir / f"{name}.yaml"
        assert rp_file.exists(), f"ReleasePlan file not found: {rp_file}"
        with open(rp_file) as f:
            return yaml.load(f)

    def _read_release_plan_text(self, name, branch="main"):
        rp_file = (
            self.temp_krd
            / "tenants-config"
            / "cluster"
            / self.config["cluster"]
            / "tenants"
            / "test-tenant"
            / "test-app"
            / branch
            / "releaseplans"
            / f"{name}.yaml"
        )
        assert rp_file.exists(), f"ReleasePlan file not found: {rp_file}"
        return rp_file.read_text()

    def _make_tech_preview_baseline_data(
        self,
        components=None,
        branch="main",
        include_tp_release_plan=True,
        include_tp_rpa=True,
        final_pipeline_extra=None,
    ):
        """Stage release plan opting into a tech-preview baseline with a configured TP target."""
        if components is None:
            components = [
                {
                    "name": "ga-comp",
                    "prod_repository": "registry.redhat.io/org/ga-comp",
                    "pipelinerun": [{"pipeline": "full-container"}],
                },
                {
                    "name": "preview-comp",
                    "tech_preview": True,
                    "prod_repository": "registry.redhat.io/org/preview-comp",
                    "pipelinerun": [{"pipeline": "full-container"}],
                },
                {
                    "name": "preview-comp-2",
                    "tech_preview": True,
                    "prod_repository": "registry.redhat.io/org/preview-comp-2",
                    "pipelinerun": [{"pipeline": "full-container"}],
                },
                {
                    "name": "preview-no-prod",
                    "tech_preview": True,
                    "pipelinerun": [{"pipeline": "full-container"}],
                },
                {
                    "name": "preview-filtered",
                    "tech_preview": True,
                    "prod_repository": "registry.redhat.io/org/preview-filtered",
                    "pipelinerun": [{"pipeline": "full-container"}],
                },
            ]

        rpa_common = {
            "policy": "policy",
            "service_account": "sa",
            "pipeline_path": "p.yaml",
            "product_name": "P",
            "product_version": "1.0",
        }
        rpas = [
            {**rpa_common, "name": "test-app-stage", "intention": "staging"},
        ]
        if include_tp_rpa:
            rpas.append(
                {
                    **rpa_common,
                    "name": "test-app-tech-preview-prod",
                    "intention": "production",
                    "components": ["ga-comp", "preview-comp", "preview-comp-2", "preview-no-prod"],
                }
            )

        final_pipeline = {
            "url": "https://github.com/red-hat-data-services/aipcc-konflux-data",
            "revision": "main",
            "path_in_repo": "pipelines/acs-scan-diff.yaml",
            "service_account_name": "finalpipeline-sa",
            "tech_preview_baseline": True,
            **(final_pipeline_extra or {}),
        }
        release_plans = [
            {
                "name": "test-app-stage",
                "grace_period": 30,
                "autorelease": True,
                "final_pipeline": final_pipeline,
            }
        ]
        if include_tp_release_plan:
            release_plans.append(
                {"name": "test-app-tech-preview-prod", "grace_period": 30, "autorelease": False}
            )

        return self._make_data(
            components=components, rpas=rpas, branch=branch, release_plans=release_plans
        )

    # --- release_type auto-detection ---

    def test_release_type_auto_detect_cdn_from_disk_image_pipeline(self):
        """disk-image build pipeline auto-detects to release_type=cdn."""
        data = self._make_data(
            components=[
                {
                    "name": "disk-comp",
                    "pipelinerun": [{"pipeline": "disk-image", "image_type": "iso"}],
                    "rpa_values": {
                        "staged": {
                            "destination": "dest",
                            "version": "1.0",
                            "files": [{"filename": "f.iso", "source": "s.iso"}],
                        },
                        "contentGateway": {
                            "productName": "P",
                            "productCode": "C",
                            "productVersionName": "1.0",
                            "filePrefix": "p",
                            "contentType": "disk-image",
                        },
                    },
                }
            ],
            rpas=[
                {
                    "name": "test-stage",
                    "policy": "pol",
                    "cdn_env": "stage",
                    "service_account": "sa",
                    "pipeline_path": "pipelines/cdn.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                }
            ],
        )
        self._render(data)
        rpa = self._read_rpa("test-stage")
        comp = rpa["spec"]["data"]["mapping"]["components"][0]
        assert "contentGateway" in comp
        assert "repositories" not in comp

    def test_release_type_auto_detect_container_from_full_container_pipeline(self):
        """full-container build pipeline auto-detects to release_type=container."""
        data = self._make_data(
            components=[
                {
                    "name": "cont-comp",
                    "pipelinerun": [{"pipeline": "full-container"}],
                    "stage_repository": "quay.io/org/stage",
                    "prod_repository": "quay.io/org/prod",
                }
            ],
            rpas=[
                {
                    "name": "test-stage",
                    "policy": "pol",
                    "service_account": "sa",
                    "pipeline_path": "pipelines/container.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                }
            ],
        )
        self._render(data)
        rpa = self._read_rpa("test-stage")
        comp = rpa["spec"]["data"]["mapping"]["components"][0]
        assert "repositories" in comp
        assert "contentGateway" not in comp

    def test_release_type_explicit_overrides_auto_detect(self):
        """Explicit release_type on RPA overrides auto-detection from build pipeline."""
        data = self._make_data(
            components=[
                {
                    "name": "disk-comp",
                    "pipelinerun": [{"pipeline": "disk-image", "image_type": "raw"}],
                    "rpa_values": {
                        "contentType": "disk-image",
                        "staged": {
                            "destination": "d",
                            "version": "1.0",
                            "files": [{"filename": "f", "source": "s"}],
                        },
                        "productInfo": {
                            "filePrefix": "p",
                            "productCode": "C",
                            "productName": "N",
                            "productVersionName": "1.0",
                        },
                        "starmap": [{"cloud": "aws"}],
                    },
                }
            ],
            rpas=[
                {
                    "name": "test-marketplace-stage",
                    "release_type": "marketplace",
                    "policy": "pol",
                    "cdn_env": "stage",
                    "service_account": "sa",
                    "pipeline_path": "pipelines/marketplace.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                    "components": ["disk-comp"],
                }
            ],
        )
        self._render(data)
        rpa = self._read_rpa("test-marketplace-stage")
        comp = rpa["spec"]["data"]["mapping"]["components"][0]
        assert "productInfo" in comp
        assert "starmap" in comp
        assert "contentGateway" not in comp

    # --- validation errors ---

    def test_cdn_missing_rpa_values_raises(self):
        """CDN release with component missing rpa_values raises ValueError."""
        data = self._make_data(
            components=[
                {
                    "name": "disk-comp",
                    "pipelinerun": [{"pipeline": "disk-image", "image_type": "iso"}],
                }
            ],
            rpas=[
                {
                    "name": "test-stage",
                    "policy": "pol",
                    "cdn_env": "stage",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                }
            ],
        )
        with pytest.raises(ValueError, match="missing required 'rpa_values'"):
            self._render(data)

    def test_cdn_missing_staged_raises(self):
        """CDN release with rpa_values missing 'staged' block raises ValueError."""
        data = self._make_data(
            components=[
                {
                    "name": "disk-comp",
                    "pipelinerun": [{"pipeline": "disk-image", "image_type": "iso"}],
                    "rpa_values": {
                        "contentGateway": {
                            "productName": "P",
                            "productCode": "C",
                            "productVersionName": "1.0",
                            "filePrefix": "p",
                            "contentType": "disk-image",
                        },
                    },
                }
            ],
            rpas=[
                {
                    "name": "test-stage",
                    "policy": "pol",
                    "cdn_env": "stage",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                }
            ],
        )
        with pytest.raises(ValueError, match="missing required 'staged'"):
            self._render(data)

    def test_cdn_missing_content_gateway_raises(self):
        """CDN release with rpa_values missing 'contentGateway' raises ValueError."""
        data = self._make_data(
            components=[
                {
                    "name": "disk-comp",
                    "pipelinerun": [{"pipeline": "disk-image", "image_type": "iso"}],
                    "rpa_values": {
                        "staged": {
                            "destination": "d",
                            "version": "1.0",
                            "files": [{"filename": "f", "source": "s"}],
                        },
                    },
                }
            ],
            rpas=[
                {
                    "name": "test-stage",
                    "policy": "pol",
                    "cdn_env": "stage",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                }
            ],
        )
        with pytest.raises(ValueError, match="missing required 'contentGateway'"):
            self._render(data)

    def test_marketplace_missing_product_info_raises(self):
        """Marketplace release missing 'productInfo' raises ValueError."""
        data = self._make_data(
            components=[
                {
                    "name": "comp",
                    "pipelinerun": [{"pipeline": "disk-image", "image_type": "raw"}],
                    "rpa_values": {
                        "staged": {
                            "destination": "d",
                            "version": "1.0",
                            "files": [{"filename": "f", "source": "s"}],
                        },
                        "starmap": [{"cloud": "aws"}],
                    },
                }
            ],
            rpas=[
                {
                    "name": "test-stage",
                    "release_type": "marketplace",
                    "policy": "pol",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                    "components": ["comp"],
                }
            ],
        )
        with pytest.raises(ValueError, match="missing required 'productInfo'"):
            self._render(data)

    def test_marketplace_missing_starmap_raises(self):
        """Marketplace release missing 'starmap' raises ValueError."""
        data = self._make_data(
            components=[
                {
                    "name": "comp",
                    "pipelinerun": [{"pipeline": "disk-image", "image_type": "raw"}],
                    "rpa_values": {
                        "staged": {
                            "destination": "d",
                            "version": "1.0",
                            "files": [{"filename": "f", "source": "s"}],
                        },
                        "productInfo": {
                            "filePrefix": "p",
                            "productCode": "C",
                            "productName": "N",
                            "productVersionName": "1.0",
                        },
                    },
                }
            ],
            rpas=[
                {
                    "name": "test-stage",
                    "release_type": "marketplace",
                    "policy": "pol",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                    "components": ["comp"],
                }
            ],
        )
        with pytest.raises(ValueError, match="missing required 'starmap'"):
            self._render(data)

    # --- per-RPA component overrides ---

    def test_per_rpa_component_override_replaces_rpa_values(self):
        """Per-RPA component rpa_values override replaces component-level rpa_values."""
        data = self._make_data(
            components=[
                {
                    "name": "disk-comp",
                    "pipelinerun": [{"pipeline": "disk-image", "image_type": "raw"}],
                    "rpa_values": {
                        "staged": {
                            "destination": "cdn-dest",
                            "version": "3.4",
                            "files": [{"filename": "cdn.raw.gz", "source": "disk.raw.gz"}],
                        },
                        "contentGateway": {
                            "productName": "CDN Product",
                            "productCode": "CDN",
                            "productVersionName": "3.4.0",
                            "filePrefix": "cdn-prefix",
                            "contentType": "disk-image",
                        },
                    },
                }
            ],
            rpas=[
                {
                    "name": "test-marketplace-stage",
                    "release_type": "marketplace",
                    "policy": "pol",
                    "cdn_env": "stage",
                    "service_account": "sa",
                    "pipeline_path": "pipelines/marketplace.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                    "components": [
                        {
                            "name": "disk-comp",
                            "rpa_values": {
                                "contentType": "disk-image",
                                "staged": {
                                    "destination": "mkt-dest",
                                    "version": "3.4.0",
                                    "files": [{"filename": "mkt.raw.gz", "source": "disk.raw.gz"}],
                                },
                                "productInfo": {
                                    "filePrefix": "mkt-prefix",
                                    "productCode": "MKT",
                                    "productName": "Mkt Product",
                                    "productVersionName": "3.4.0",
                                },
                                "starmap": [
                                    {"cloud": "aws", "name": "test-aws", "workflow": "stratosphere"}
                                ],
                            },
                        }
                    ],
                }
            ],
        )
        self._render(data)
        rpa = self._read_rpa("test-marketplace-stage")
        comp = rpa["spec"]["data"]["mapping"]["components"][0]
        assert comp["staged"]["destination"] == "mkt-dest"
        assert comp["staged"]["version"] == "3.4.0"
        assert comp["productInfo"]["productCode"] == "MKT"
        assert "contentGateway" not in comp

    def test_per_rpa_string_filter_uses_component_rpa_values(self):
        """String entries in RPA components list act as name filter, using component-level rpa_values."""
        data = self._make_data(
            components=[
                {
                    "name": "comp-a",
                    "pipelinerun": [{"pipeline": "disk-image", "image_type": "iso"}],
                    "rpa_values": {
                        "staged": {
                            "destination": "d-a",
                            "version": "1.0",
                            "files": [{"filename": "a.iso", "source": "s.iso"}],
                        },
                        "contentGateway": {
                            "productName": "A",
                            "productCode": "A",
                            "productVersionName": "1.0",
                            "filePrefix": "a",
                            "contentType": "disk-image",
                        },
                    },
                },
                {
                    "name": "comp-b",
                    "pipelinerun": [{"pipeline": "disk-image", "image_type": "iso"}],
                    "rpa_values": {
                        "staged": {
                            "destination": "d-b",
                            "version": "2.0",
                            "files": [{"filename": "b.iso", "source": "s.iso"}],
                        },
                        "contentGateway": {
                            "productName": "B",
                            "productCode": "B",
                            "productVersionName": "2.0",
                            "filePrefix": "b",
                            "contentType": "disk-image",
                        },
                    },
                },
            ],
            rpas=[
                {
                    "name": "test-stage",
                    "policy": "pol",
                    "cdn_env": "stage",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                    "components": ["comp-a"],
                }
            ],
        )
        self._render(data)
        rpa = self._read_rpa("test-stage")
        comps = rpa["spec"]["data"]["mapping"]["components"]
        assert len(comps) == 1
        assert comps[0]["staged"]["destination"] == "d-a"

    def test_mixed_string_and_object_components(self):
        """RPA components list can mix string filters and object overrides."""
        data = self._make_data(
            components=[
                {
                    "name": "cdn-comp",
                    "pipelinerun": [{"pipeline": "disk-image", "image_type": "iso"}],
                    "rpa_values": {
                        "contentType": "disk-image",
                        "staged": {
                            "destination": "d",
                            "version": "1.0",
                            "files": [{"filename": "f", "source": "s"}],
                        },
                        "productInfo": {
                            "filePrefix": "p",
                            "productCode": "C",
                            "productName": "N",
                            "productVersionName": "1.0",
                        },
                        "starmap": [{"cloud": "aws"}],
                    },
                },
                {
                    "name": "mkt-comp",
                    "pipelinerun": [{"pipeline": "disk-image", "image_type": "raw"}],
                },
            ],
            rpas=[
                {
                    "name": "test-marketplace-stage",
                    "release_type": "marketplace",
                    "policy": "pol",
                    "cdn_env": "stage",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                    "components": [
                        "cdn-comp",
                        {
                            "name": "mkt-comp",
                            "rpa_values": {
                                "contentType": "disk-image",
                                "staged": {
                                    "destination": "d2",
                                    "version": "2.0",
                                    "files": [{"filename": "f2", "source": "s2"}],
                                },
                                "productInfo": {
                                    "filePrefix": "p2",
                                    "productCode": "C2",
                                    "productName": "N2",
                                    "productVersionName": "2.0",
                                },
                                "starmap": [{"cloud": "azure"}],
                            },
                        },
                    ],
                }
            ],
        )
        self._render(data)
        rpa = self._read_rpa("test-marketplace-stage")
        comps = rpa["spec"]["data"]["mapping"]["components"]
        assert len(comps) == 2
        assert comps[0]["staged"]["destination"] == "d"
        assert comps[1]["staged"]["destination"] == "d2"

    # --- CDN env is explicit, no guesswork ---

    def test_cdn_env_not_auto_generated(self):
        """CDN env is NOT auto-generated from intention — must be explicit."""
        data = self._make_data(
            components=[
                {
                    "name": "comp",
                    "pipelinerun": [{"pipeline": "disk-image", "image_type": "iso"}],
                    "rpa_values": {
                        "staged": {
                            "destination": "d",
                            "version": "1.0",
                            "files": [{"filename": "f", "source": "s"}],
                        },
                        "contentGateway": {
                            "productName": "P",
                            "productCode": "C",
                            "productVersionName": "1.0",
                            "filePrefix": "p",
                            "contentType": "disk-image",
                        },
                    },
                }
            ],
            rpas=[
                {
                    "name": "test-stage",
                    "policy": "pol",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                    # cdn_env intentionally omitted
                }
            ],
        )
        self._render(data)
        rpa = self._read_rpa("test-stage")
        assert "cdn" not in rpa["spec"]["data"]

    def test_cdn_env_explicit_renders(self):
        """Explicit cdn_env renders the cdn block."""
        data = self._make_data(
            components=[
                {
                    "name": "comp",
                    "pipelinerun": [{"pipeline": "disk-image", "image_type": "iso"}],
                    "rpa_values": {
                        "staged": {
                            "destination": "d",
                            "version": "1.0",
                            "files": [{"filename": "f", "source": "s"}],
                        },
                        "contentGateway": {
                            "productName": "P",
                            "productCode": "C",
                            "productVersionName": "1.0",
                            "filePrefix": "p",
                            "contentType": "disk-image",
                        },
                    },
                }
            ],
            rpas=[
                {
                    "name": "test-stage",
                    "policy": "pol",
                    "cdn_env": "production",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "production",
                    "product_name": "P",
                    "product_version": "1.0",
                }
            ],
        )
        self._render(data)
        rpa = self._read_rpa("test-stage")
        assert rpa["spec"]["data"]["cdn"]["env"] == "production"

    # --- pushSourceContainer defaults ---

    def test_push_source_container_default_false_for_cdn(self):
        """pushSourceContainer defaults to false for CDN release type."""
        data = self._make_data(
            components=[
                {
                    "name": "comp",
                    "pipelinerun": [{"pipeline": "disk-image", "image_type": "iso"}],
                    "rpa_values": {
                        "staged": {
                            "destination": "d",
                            "version": "1.0",
                            "files": [{"filename": "f", "source": "s"}],
                        },
                        "contentGateway": {
                            "productName": "P",
                            "productCode": "C",
                            "productVersionName": "1.0",
                            "filePrefix": "p",
                            "contentType": "disk-image",
                        },
                    },
                }
            ],
            rpas=[
                {
                    "name": "test-stage",
                    "policy": "pol",
                    "cdn_env": "stage",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                }
            ],
        )
        self._render(data)
        rpa = self._read_rpa("test-stage")
        assert rpa["spec"]["data"]["mapping"]["defaults"]["pushSourceContainer"] is False

    def test_push_source_container_default_true_for_container(self):
        """pushSourceContainer defaults to true for container release type."""
        data = self._make_data(
            components=[
                {
                    "name": "comp",
                    "pipelinerun": [{"pipeline": "full-container"}],
                    "stage_repository": "quay.io/org/stage",
                    "prod_repository": "quay.io/org/prod",
                }
            ],
            rpas=[
                {
                    "name": "test-stage",
                    "policy": "pol",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                }
            ],
        )
        self._render(data)
        rpa = self._read_rpa("test-stage")
        assert rpa["spec"]["data"]["mapping"]["defaults"]["pushSourceContainer"] is True

    def test_invalid_release_type_raises(self):
        """Invalid release_type value raises ValueError."""
        data = self._make_data(
            components=[
                {
                    "name": "comp",
                    "pipelinerun": [{"pipeline": "disk-image", "image_type": "iso"}],
                    "rpa_values": {
                        "staged": {
                            "destination": "d",
                            "version": "1.0",
                            "files": [{"filename": "f", "source": "s"}],
                        },
                        "contentGateway": {
                            "productName": "P",
                            "productCode": "C",
                            "productVersionName": "1.0",
                            "filePrefix": "fp",
                            "contentType": "disk-image",
                        },
                    },
                }
            ],
            rpas=[
                {
                    "name": "test-stage",
                    "release_type": "cdnn",
                    "policy": "pol",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                }
            ],
        )
        with pytest.raises(ValueError, match="Invalid release_type 'cdnn'"):
            self._render(data)

    # --- finalPipeline ---

    def test_release_plan_without_final_pipeline_omits_block(self):
        """finalPipeline is omitted from the ReleasePlan when not configured."""
        data = self._make_data(
            components=[{"name": "comp", "pipelinerun": [{"pipeline": "full-container"}]}],
            rpas=[
                {
                    "name": "test-stage",
                    "policy": "pol",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                }
            ],
        )
        self._render(data)
        rp = self._read_release_plan("test-stage")
        assert "finalPipeline" not in rp["spec"]

    def test_release_plan_with_final_pipeline_renders_block(self):
        """finalPipeline config is threaded through to the rendered ReleasePlan."""
        data = self._make_data(
            components=[{"name": "comp", "pipelinerun": [{"pipeline": "full-container"}]}],
            rpas=[
                {
                    "name": "test-stage",
                    "policy": "pol",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                }
            ],
            release_plan_extra={
                "final_pipeline": {
                    "url": "https://github.com/aipcc-cicd/konflux-data",
                    "revision": "main",
                    "path_in_repo": "pipelines/copy-clair-scan-results.yaml",
                    "service_account_name": "finalpipeline-sa",
                }
            },
        )
        self._render(data)
        rp = self._read_release_plan("test-stage")
        final_pipeline = rp["spec"]["finalPipeline"]
        assert final_pipeline["serviceAccountName"] == "finalpipeline-sa"
        params = {p["name"]: p["value"] for p in final_pipeline["pipelineRef"]["params"]}
        assert params == {
            "url": "https://github.com/aipcc-cicd/konflux-data",
            "revision": "main",
            "pathInRepo": "pipelines/copy-clair-scan-results.yaml",
        }
        assert "params" not in final_pipeline
        assert "taskRunSpecs" not in final_pipeline
        assert "timeouts" not in final_pipeline

    def test_release_plan_with_final_pipeline_params_renders_extra_params(self):
        """Optional finalPipeline.params entries are rendered when provided."""
        data = self._make_data(
            components=[{"name": "comp", "pipelinerun": [{"pipeline": "full-container"}]}],
            rpas=[
                {
                    "name": "test-stage",
                    "policy": "pol",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                }
            ],
            release_plan_extra={
                "final_pipeline": {
                    "url": "https://github.com/aipcc-cicd/konflux-data",
                    "revision": "main",
                    "path_in_repo": "pipelines/copy-clair-scan-results.yaml",
                    "service_account_name": "finalpipeline-sa",
                    "params": [{"name": "foo", "value": "bar"}],
                }
            },
        )
        self._render(data)
        rp = self._read_release_plan("test-stage")
        final_pipeline = rp["spec"]["finalPipeline"]
        assert final_pipeline["params"] == [{"name": "foo", "value": "bar"}]

    def test_release_plan_with_final_pipeline_task_run_specs(self):
        """Optional finalPipeline.task_run_specs are rendered as native Tekton
        taskRunSpecs entries, not as pipeline params."""
        data = self._make_data(
            components=[{"name": "comp", "pipelinerun": [{"pipeline": "full-container"}]}],
            rpas=[
                {
                    "name": "test-stage",
                    "policy": "pol",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                }
            ],
            release_plan_extra={
                "final_pipeline": {
                    "url": "https://github.com/aipcc-cicd/konflux-data",
                    "revision": "main",
                    "path_in_repo": "pipelines/copy-clair-scan-results.yaml",
                    "service_account_name": "finalpipeline-sa",
                    "task_run_specs": [
                        {
                            "pipelineTaskName": "scan",
                            "serviceAccountName": "build-pipeline-base-image-cpu-3-5",
                        }
                    ],
                }
            },
        )
        self._render(data)
        rp = self._read_release_plan("test-stage")
        final_pipeline = rp["spec"]["finalPipeline"]
        task_run_specs = final_pipeline["taskRunSpecs"]
        assert task_run_specs == [
            {
                "pipelineTaskName": "scan",
                "serviceAccountName": "build-pipeline-base-image-cpu-3-5",
            }
        ]
        assert "params" not in final_pipeline
        # KRD lint requires the list dash to be indented under its parent key.
        assert task_run_specs.lc.item(0)[1] == final_pipeline.lc.key("taskRunSpecs")[1] + 4

    def test_release_plan_with_final_pipeline_timeouts(self):
        """Optional finalPipeline.timeouts are rendered as a native Tekton timeouts
        mapping, keeping the duration value a string."""
        data = self._make_data(
            components=[{"name": "comp", "pipelinerun": [{"pipeline": "full-container"}]}],
            rpas=[
                {
                    "name": "test-stage",
                    "policy": "pol",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                }
            ],
            release_plan_extra={
                "final_pipeline": {
                    "url": "https://github.com/aipcc-cicd/konflux-data",
                    "revision": "main",
                    "path_in_repo": "pipelines/copy-clair-scan-results.yaml",
                    "service_account_name": "finalpipeline-sa",
                    "timeouts": {"pipeline": "2h20m"},
                }
            },
        )
        self._render(data)
        rp = self._read_release_plan("test-stage")
        assert rp["spec"]["finalPipeline"]["timeouts"] == {"pipeline": "2h20m"}

    def test_release_plan_with_partial_final_pipeline_raises(self):
        """A final_pipeline dict missing required sub-fields fails loudly instead of
        silently rendering empty string values into the ReleasePlan."""
        data = self._make_data(
            components=[{"name": "comp", "pipelinerun": [{"pipeline": "full-container"}]}],
            rpas=[
                {
                    "name": "test-stage",
                    "policy": "pol",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                }
            ],
            release_plan_extra={
                "final_pipeline": {
                    "url": "https://github.com/aipcc-cicd/konflux-data",
                    "revision": "main",
                }
            },
        )
        with pytest.raises(
            ValueError, match=r"missing required field\(s\).*path_in_repo.*service_account_name"
        ):
            self._render(data)

    # --- finalPipeline tech-preview baseline ---

    def test_tech_preview_baseline_generates_routing_params(self):
        """Opt-in derives the TP prod plan name and routes exactly the TP RPA members,
        keeping non-reserved manual params."""
        data = self._make_tech_preview_baseline_data(
            final_pipeline_extra={"params": [{"name": "allow-no-prod-baseline", "value": "true"}]}
        )
        self._render(data)
        rp = self._read_release_plan("test-app-stage")
        params = {p["name"]: p["value"] for p in rp["spec"]["finalPipeline"]["params"]}
        assert params == {
            "allow-no-prod-baseline": "true",
            "tech-preview-prod-release-plan": "test-app-tech-preview-prod",
            "tech-preview-components": "preview-comp\npreview-comp-2",
        }

    def test_tech_preview_baseline_renders_components_as_literal_block(self):
        """The generated component list is a readable literal block, one name per line."""
        data = self._make_tech_preview_baseline_data()
        self._render(data)
        text = self._read_release_plan_text("test-app-stage")
        assert ("        value: |-\n          preview-comp\n          preview-comp-2\n") in text

    def test_tech_preview_baseline_branch_versions_plan_and_components(self):
        """Branch configs suffix the derived plan name and the routed component names."""
        data = self._make_tech_preview_baseline_data(branch="release-trailing")
        self._render(data)
        rp = self._read_release_plan("test-app-stage-release-trailing", branch="release-trailing")
        params = {p["name"]: p["value"] for p in rp["spec"]["finalPipeline"]["params"]}
        assert params["tech-preview-prod-release-plan"] == (
            "test-app-tech-preview-prod-release-trailing"
        )
        assert params["tech-preview-components"] == (
            "preview-comp-release-trailing\npreview-comp-2-release-trailing"
        )

    def test_tech_preview_baseline_rejects_target_classified_as_stage(self):
        data = self._make_tech_preview_baseline_data(branch="release/stage")
        with pytest.raises(ValueError, match="would be treated as a stage RPA"):
            self._render(data)

    def test_tech_preview_baseline_omitted_when_not_opted_in(self):
        data = self._make_tech_preview_baseline_data(
            final_pipeline_extra={"tech_preview_baseline": False}
        )
        self._render(data)
        rp = self._read_release_plan("test-app-stage")
        assert "params" not in rp["spec"]["finalPipeline"]

    def test_tech_preview_baseline_omitted_when_no_components_routed(self):
        data = self._make_tech_preview_baseline_data(
            components=[
                {
                    "name": "ga-comp",
                    "prod_repository": "registry.redhat.io/org/ga-comp",
                    "pipelinerun": [{"pipeline": "full-container"}],
                }
            ],
            include_tp_release_plan=False,
            include_tp_rpa=False,
        )
        self._render(data)
        rp = self._read_release_plan("test-app-stage")
        assert "params" not in rp["spec"]["finalPipeline"]

    @pytest.mark.parametrize(
        "param_name",
        ["tech-preview-prod-release-plan", "tech-preview-components", "prod-release-plan"],
    )
    def test_tech_preview_baseline_rejects_manual_reserved_param(self, param_name):
        data = self._make_tech_preview_baseline_data(
            final_pipeline_extra={"params": [{"name": param_name, "value": "manual"}]}
        )
        with pytest.raises(ValueError, match="conflicts with manually supplied"):
            self._render(data)

    def test_tech_preview_baseline_requires_configured_release_plan_and_rpa(self):
        data = self._make_tech_preview_baseline_data(include_tp_release_plan=False)
        with pytest.raises(ValueError, match="must be configured as both"):
            self._render(data)

        data = self._make_tech_preview_baseline_data(include_tp_rpa=False)
        with pytest.raises(ValueError, match="must be configured as both"):
            self._render(data)

    def test_tech_preview_baseline_requires_stage_plan_name(self):
        data = self._make_data(
            components=[
                {
                    "name": "ga-comp",
                    "prod_repository": "registry.redhat.io/org/ga-comp",
                    "pipelinerun": [{"pipeline": "full-container"}],
                }
            ],
            rpas=[
                {
                    "name": "test-app-prod",
                    "policy": "policy",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "production",
                    "product_name": "P",
                    "product_version": "1.0",
                }
            ],
            release_plan_extra={
                "final_pipeline": {
                    "url": "https://github.com/red-hat-data-services/aipcc-konflux-data",
                    "revision": "main",
                    "path_in_repo": "pipelines/acs-scan-diff.yaml",
                    "service_account_name": "finalpipeline-sa",
                    "tech_preview_baseline": True,
                }
            },
        )
        with pytest.raises(ValueError, match="name ends in '-stage'"):
            self._render(data)

    def test_release_plan_default_author(self):
        """ReleasePlan defaults release.appstudio.openshift.io/author to 'aipcc-productization'."""
        data = self._make_data(
            components=[{"name": "comp", "pipelinerun": [{"pipeline": "full-container"}]}],
            rpas=[
                {
                    "name": "test-stage",
                    "policy": "pol",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                }
            ],
        )
        self._render(data)
        rp = self._read_release_plan("test-stage")
        assert (
            rp["metadata"]["labels"]["release.appstudio.openshift.io/author"]
            == "aipcc-productization"
        )
        assert (
            rp["metadata"]["labels"]["release.appstudio.openshift.io/standing-attribution"]
            == "true"
        )

    def test_release_plan_custom_author(self):
        """ReleasePlan uses explicit author when specified in release_plan config."""
        data = self._make_data(
            components=[{"name": "comp", "pipelinerun": [{"pipeline": "full-container"}]}],
            rpas=[
                {
                    "name": "test-stage",
                    "policy": "pol",
                    "service_account": "sa",
                    "pipeline_path": "p.yaml",
                    "intention": "staging",
                    "product_name": "P",
                    "product_version": "1.0",
                }
            ],
            release_plan_extra={"author": "custom-team"},
        )
        self._render(data)
        rp = self._read_release_plan("test-stage")
        assert rp["metadata"]["labels"]["release.appstudio.openshift.io/author"] == "custom-team"


if __name__ == "__main__":
    # Allow running tests directly
    pytest.main([__file__])
