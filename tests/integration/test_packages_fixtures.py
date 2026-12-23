from __future__ import print_function

import importlib.util
import json
import os

import pytest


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

FIXTURES_DIR = os.path.join(
    TEST_DIR,
    "fixtures",
    "packages"
)


def load_packages_module():
    spec = importlib.util.spec_from_file_location(
        "packages_integration_test",
        PACKAGES_PATH
    )

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    return module


def read_file(path):
    if not os.path.exists(path):
        return ""

    with open(path, "r") as handle:
        return handle.read()


def read_rc(path):
    with open(path, "r") as handle:
        return int(handle.read().strip())


def load_fixture(directory):
    with open(
        os.path.join(directory, "fixture.json"),
        "r"
    ) as handle:
        metadata = json.load(handle)

    return Fixture(directory, metadata)


class Fixture(object):

    def __init__(self, directory, metadata):
        self.directory = directory
        self.metadata = metadata

    @property
    def manager(self):
        return self.metadata["manager"]

    @property
    def expected(self):
        return self.metadata["expected"]

    def command_result(self, name):
        stdout = read_file(
            os.path.join(
                self.directory,
                name + ".stdout"
            )
        )

        stderr = read_file(
            os.path.join(
                self.directory,
                name + ".stderr"
            )
        )

        rc = read_rc(
            os.path.join(
                self.directory,
                name + ".rc"
            )
        )

        return rc, stdout, stderr


def fixture_directories():
    if not os.path.isdir(FIXTURES_DIR):
        return []

    result = []

    for name in sorted(os.listdir(FIXTURES_DIR)):
        directory = os.path.join(
            FIXTURES_DIR,
            name
        )

        if not os.path.isdir(directory):
            continue

        if not os.path.exists(
            os.path.join(directory, "fixture.json")
        ):
            continue

        result.append(directory)

    return result


@pytest.mark.parametrize(
    "fixture_directory",
    fixture_directories(),
    ids=lambda path: os.path.basename(path)
)
def test_real_package_manager_fixture(fixture_directory):
    packages = load_packages_module()
    fixture = load_fixture(fixture_directory)

    if fixture.manager == "apt":
        test_apt_fixture(
            packages,
            fixture
        )

    elif fixture.manager in ("yum", "dnf"):
        test_rpm_fixture(
            packages,
            fixture
        )

    else:
        pytest.fail(
            "Unsupported fixture manager: {}".format(
                fixture.manager
            )
        )


def test_apt_fixture(packages, fixture):
    rc, stdout, stderr = fixture.command_result(
        "apt_list_upgradable"
    )

    assert rc == 0

    upgradable = packages.apt_parse_upgradable_list(
        stdout
    )

    rc, stdout, stderr = fixture.command_result(
        "apt_simulate_upgrade"
    )

    assert rc == 0

    security = set()

    for raw_line in stdout.splitlines():
        line = raw_line.strip()

        if not line.startswith("Inst "):
            continue

        if "security" not in line.lower():
            continue

        fields = line.split()

        if len(fields) >= 2:
            security.add(fields[1])

    assert len(upgradable) == fixture.expected["upgradable"]

    assert len(security) == fixture.expected["security"]


def test_rpm_fixture(packages, fixture):
    manager = fixture.manager

    check_name = "{}_check_update".format(
        manager
    )

    rc, stdout, stderr = fixture.command_result(
        check_name
    )

    assert rc in (0, 100)

    if rc == 0:
        upgradable = 0
    else:
        upgradable = len(
            packages.rpm_parse_check_update(
                stdout
            )
        )

    assert (
        upgradable
        == fixture.expected["upgradable"]
    )

    security_name = (
        "{}_updateinfo_updates_security".format(
            manager
        )
    )

    rc, stdout, stderr = fixture.command_result(
        security_name
    )

    if rc in (0, 100):
        security = (
            packages.rpm_parse_security_updates(
                stdout
            )
        )
    else:
        fallback_name = (
            "{}_updateinfo_security".format(
                manager
            )
        )

        rc, stdout, stderr = fixture.command_result(
            fallback_name
        )

        if rc in (0, 100):
            security = (
                packages.rpm_parse_security_updates(
                    stdout
                )
            )
        else:
            security = 0

    assert (
        security
        == fixture.expected["security"]
    )


@pytest.mark.parametrize(
    "fixture_directory",
    fixture_directories(),
    ids=lambda path: os.path.basename(path)
)
def test_fixture_has_valid_expected_values(
    fixture_directory
):
    fixture = load_fixture(
        fixture_directory
    )

    expected = fixture.expected

    assert expected["upgradable"] >= 0
    assert expected["security"] >= 0

    assert expected["reboot_required"] in (
        0,
        1
    )