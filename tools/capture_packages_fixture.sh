#!/bin/bash

set -u

if [ $# -ne 1 ]; then
    echo "Usage: $0 <output-directory>"
    echo
    echo "Example:"
    echo "  $0 /tmp/debian-12"
    exit 1
fi

OUTPUT_DIR="$1"

mkdir -p "$OUTPUT_DIR"


run_capture()
{
    NAME="$1"
    shift

    echo "Running: $*"

    "$@" \
        >"$OUTPUT_DIR/${NAME}.stdout" \
        2>"$OUTPUT_DIR/${NAME}.stderr"

    RC=$?

    echo "$RC" \
        >"$OUTPUT_DIR/${NAME}.rc"

    echo "  exit code: $RC"

    return 0
}


capture_common()
{
    run_capture \
        uname_r \
        uname -r

    if [ -f /etc/os-release ]; then
        cp /etc/os-release \
            "$OUTPUT_DIR/os-release.txt"
    fi

    python3 --version \
        >"$OUTPUT_DIR/python-version.txt" \
        2>&1
}


capture_apt()
{
    echo "Detected APT"

    run_capture \
        apt_update \
        apt-get update -qq

    run_capture \
        apt_list_upgradable \
        apt list --upgradable

    run_capture \
        apt_simulate_upgrade \
        apt-get \
            -s \
            -o Debug::NoLocking=true \
            upgrade

    if [ -e /run/reboot-required ] || \
       [ -e /var/run/reboot-required ]; then

        touch \
            "$OUTPUT_DIR/reboot_required"
    fi
}


capture_dnf()
{
    echo "Detected DNF"

    run_capture \
        dnf_makecache \
        dnf -q makecache --refresh

    run_capture \
        dnf_check_update \
        dnf -q check-update

    run_capture \
        dnf_updateinfo_updates_security \
        dnf \
            -q \
            updateinfo \
            list \
            updates \
            security

    run_capture \
        dnf_updateinfo_security \
        dnf \
            -q \
            updateinfo \
            list \
            security

    run_capture \
        dnf_needs_restarting \
        dnf \
            -q \
            needs-restarting \
            -r

    if command -v needs-restarting \
        >/dev/null 2>&1
    then
        run_capture \
            needs_restarting \
            needs-restarting -r
    fi

    capture_rpm_kernels
}


capture_yum()
{
    echo "Detected YUM"

    run_capture \
        yum_makecache \
        yum -q makecache

    run_capture \
        yum_check_update \
        yum -q check-update

    run_capture \
        yum_updateinfo_updates_security \
        yum \
            -q \
            updateinfo \
            list \
            updates \
            security

    run_capture \
        yum_updateinfo_security \
        yum \
            -q \
            updateinfo \
            list \
            security

    if command -v needs-restarting \
        >/dev/null 2>&1
    then
        run_capture \
            needs_restarting \
            needs-restarting -r
    fi

    capture_rpm_kernels
}


capture_rpm_kernels()
{
    run_capture \
        rpm_kernel \
        rpm \
            -q \
            --qf \
            '%{INSTALLTIME} %{VERSION}-%{RELEASE}.%{ARCH}\n' \
            kernel

    run_capture \
        rpm_kernel_core \
        rpm \
            -q \
            --qf \
            '%{INSTALLTIME} %{VERSION}-%{RELEASE}.%{ARCH}\n' \
            kernel-core
}


capture_common


if command -v apt-get >/dev/null 2>&1
then
    MANAGER="apt"
    capture_apt

elif command -v dnf >/dev/null 2>&1
then
    MANAGER="dnf"
    capture_dnf

elif command -v yum >/dev/null 2>&1
then
    MANAGER="yum"
    capture_yum

else
    echo "No supported package manager found"
    exit 1
fi


cat >"$OUTPUT_DIR/fixture.json" <<EOF
{
  "manager": "$MANAGER",
  "expected": {
    "upgradable": -1,
    "security": -1,
    "reboot_required": -1
  }
}
EOF


echo
echo "Fixture captured:"
echo "  $OUTPUT_DIR"
echo
echo "Now edit:"
echo "  $OUTPUT_DIR/fixture.json"
echo
echo "and replace -1 with verified expected values."
