from __future__ import print_function

import importlib.util
import os

import pytest


if os.environ.get(
    "CUSTOM_EXPORTER_LIVE_TEST"
) != "1":
    pytest.skip(
        "live package tests disabled",
        allow_module_level=True
    )


TEST_DIR = os.path.dirname(
    os.path.abspath(__file__)
)

PROJECT_DIR = os.path.dirname(
    os.path.dirname(TEST_DIR)
)

PACKAGES_PATH = os.path.join(
    PROJECT_DIR,
    "collectors",
    "packages.py"
)


def load_packages_module():
    spec = importlib.util.spec_from_file_location(
        "packages_live_test",
        PACKAGES_PATH
    )

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module


def test_live_collection():
    packages = load_packages_module()

    result = packages.collect()

    assert result["upgradable"] >= 0
    assert result["security"] >= 0

    assert result["update_success"] in (
        0,
        1
    )

    assert result["reboot_required"] in (
        0,
        1
    )

    assert result["timestamp"] > 0


def test_live_prometheus_output():
    packages = load_packages_module()

    metrics = packages.collect()

    output = packages.render_prometheus(
        metrics
    )

    required = (
        "node_pkg_upgradable_packages",
        "node_pkg_security_upgradable_packages",
        "node_pkg_update_success",
        "node_pkg_reboot_required",
        "node_pkg_metrics_timestamp_seconds"
    )

    for metric in required:
        assert metric in output
