"""apps/apple/scripts/install-iphone.sh. Headless. `xcrun` and `xcodebuild` are PATH shims in a temporary folder: the xcrun shim
answers `devicectl list devices` and `device info details` from invented JSON files and logs every call; the xcodebuild shim logs
its arguments and makes an invented app. No real device, Apple service, keychain or Xcode account is touched. Every value is invented
(team ABCDE12345, the phone "Example Phone")."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "apps" / "apple" / "scripts" / "install-iphone.sh"
TEAM = "ABCDE12345"
PHONE_ID = "00000000-0000-0000-0000-0000000000A1"
PHONE2_ID = "00000000-0000-0000-0000-0000000000A2"

pytestmark = pytest.mark.skipif(
    os.name == "nt" or any(shutil.which(t) is None for t in ("bash", "python3")), reason="needs bash and python3"
)

XCRUN = r"""#!/bin/bash
echo "xcrun $*" >> "$SHIM_LOG"
[ "$1 $2 $3" = "devicectl list devices" ] || [ "$1 $2 $3 $4" = "devicectl device info details" ] || [ "$1 $2 $3" = "devicectl device install" ] || [ "$1 $2 $3" = "devicectl device process" ] || exit 99
out=""; prev=""
for a in "$@"; do [ "$prev" = "--json-output" ] && out="$a"; prev="$a"; done
case "$3" in
  devices) cp "$SHIM_STATE/devices.json" "$out" ;;
  info) if [ -f "$SHIM_STATE/details.json" ]; then cp "$SHIM_STATE/details.json" "$out"; else exit 1; fi ;;
  install) exit "${SHIM_INSTALL_STATUS:-0}" ;;
esac
if [ "$3" = process ] && [ -n "${SHIM_LAUNCH_STATUS:-}" ]; then exit "$SHIM_LAUNCH_STATUS"; fi
exit 0
"""

XCODEBUILD = r"""#!/bin/bash
echo "xcodebuild $*" >> "$SHIM_LOG"
[ -z "${SHIM_BUILD_ERROR:-}" ] || { echo "$SHIM_BUILD_ERROR" >&2; exit 65; }
derived=""; prev=""
for a in "$@"; do [ "$prev" = "-derivedDataPath" ] && derived="$a"; prev="$a"; done
mkdir -p "$derived/Build/Products/Debug-iphoneos/Midstory.app"
exit 0
"""


def device(identifier=PHONE_ID, name="Example Phone", kind="iPhone", pairing="paired", tunnel="connected", devmode="enabled", udid=None):
    """One entry of `devicectl list devices --json-output`, in the shape Xcode 16 writes (the legacy keys)."""
    dev = {
        "identifier": identifier,
        "deviceProperties": {"name": name},
        "hardwareProperties": {"deviceType": kind, "platform": "iOS", "udid": udid or identifier.replace("-", "")[:25]},
        "connectionProperties": {"pairingState": pairing, "tunnelState": tunnel, "transportType": "wired"},
    }
    if devmode is not None:
        dev["deviceProperties"]["developerModeStatus"] = devmode
    return dev


class Rig:
    def __init__(self, tmp: Path):
        self.tmp = tmp.resolve()
        bin_dir = self.tmp / "shims"
        self.state = self.tmp / "state"
        bin_dir.mkdir()
        self.state.mkdir()
        for name, body in (("xcrun", XCRUN), ("xcodebuild", XCODEBUILD)):
            (bin_dir / name).write_text(body)
            (bin_dir / name).chmod(0o755)
        self.log = self.tmp / "log.txt"
        self.log.write_text("")
        self.local = self.tmp / "Signing.local.xcconfig"
        self.local.write_text(f"DEVELOPMENT_TEAM = {TEAM}\n")
        self.derived = self.tmp / "derived"
        self.env = {
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "SHIM_LOG": str(self.log),
            "SHIM_STATE": str(self.state),
            "MIDSTORY_TESTING": "1",
            "MIDSTORY_SIGNING_LOCAL": str(self.local),
            "HOME": str(self.tmp / "home"),
        }
        self.devices(device())

    def devices(self, *devs):
        (self.state / "devices.json").write_text(json.dumps({"info": {"outcome": "success"}, "result": {"devices": list(devs)}}))

    def run(self, *args, extra_env=None):
        return subprocess.run(
            ["bash", str(SCRIPT), "--derived", str(self.derived), *args],
            capture_output=True, text=True, env={**self.env, **(extra_env or {})}, cwd=self.tmp,
        )

    def calls(self):
        return [line for line in self.log.read_text().splitlines() if line]

    def kinds(self):
        """The calls that matter, as short words, in order."""
        out = []
        for c in self.calls():
            if c.startswith("xcodebuild"):
                out.append("build")
            elif "device install app" in c:
                out.append("install")
            elif "device process launch" in c:
                out.append("launch")
        return out


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


def test_no_team_stops_before_anything(rig):
    rig.local.unlink()
    r = rig.run()
    assert r.returncode == 1
    assert "signing-setup.sh" in r.stderr
    assert rig.calls() == []


def test_no_device_stops_with_a_step_and_no_build(rig):
    rig.devices()
    r = rig.run()
    assert r.returncode == 1
    assert "no iPhone found" in r.stderr and "Plug the phone" in r.stderr
    assert rig.kinds() == []


def test_a_watch_is_not_an_iphone(rig):
    rig.devices(device(kind="appleWatch", name="Example Watch"))
    r = rig.run()
    assert r.returncode == 1 and "no iPhone found" in r.stderr


def test_a_simulated_iphone_is_not_a_phone(rig):
    # devicectl lists the Simulator's devices beside real ones: a simulated iPhone is "paired" and "connected" on this Mac
    sim = device(identifier="00000000-0000-4000-8000-00000000AAAA", name="iPhone 17 Simulator")
    sim["hardwareProperties"]["reality"] = "simulated"
    sim["connectionProperties"]["transportType"] = "sameMachine"
    rig.devices(sim)
    r = rig.run()
    assert r.returncode == 1 and "no iPhone found" in r.stderr and rig.kinds() == []
    rig.devices(sim, device())  # beside a real phone, the real one is picked with no --device needed
    r = rig.run()
    assert r.returncode == 0, r.stderr
    assert next(c for c in rig.calls() if "device install app" in c).count(PHONE_ID) == 1


def test_the_one_reachable_phone_is_picked_over_ones_paired_before(rig):
    # an old phone paired with this Mac once is listed as "unavailable" beside the one plugged in now
    old = device(identifier="00000000-0000-4000-8000-00000000BBBB", name="Old Phone", tunnel="unavailable")
    rig.devices(old, device())
    r = rig.run()
    assert r.returncode == 0, r.stderr
    assert "Using Example Phone" in r.stdout
    assert next(c for c in rig.calls() if "device install app" in c).count(PHONE_ID) == 1
    rig.devices(old, device(identifier="00000000-0000-4000-8000-00000000CCCC", name="Spare Phone", tunnel="unavailable"))
    r = rig.run()  # none reachable: still asks which, and builds nothing
    assert r.returncode == 1 and "pick one" in r.stderr


def test_unpaired_device_says_trust(rig):
    rig.devices(device(pairing="unpaired"))
    r = rig.run()
    assert r.returncode == 1
    assert "not paired" in r.stderr and "Trust" in r.stderr
    assert rig.kinds() == []


def test_unreachable_device_stops(rig):
    rig.devices(device(tunnel="unavailable"))
    r = rig.run()
    assert r.returncode == 1 and "cannot reach" in r.stderr
    assert rig.kinds() == []


def test_developer_mode_off_says_where_the_switch_is(rig):
    rig.devices(device(devmode="disabled"))
    r = rig.run()
    assert r.returncode == 1
    assert "Settings, Privacy & Security, Developer Mode" in r.stderr and "restarts" in r.stderr
    assert rig.kinds() == []


def test_developer_mode_is_read_from_the_details_when_the_list_lacks_it(rig):
    rig.devices(device(devmode=None))
    (rig.state / "details.json").write_text(json.dumps({"result": {"deviceProperties": {"developerModeStatus": "disabled"}}}))
    r = rig.run()
    assert r.returncode == 1 and "Developer Mode is off" in r.stderr
    assert any("device info details --device " + PHONE_ID in c for c in rig.calls())
    assert rig.kinds() == []


def test_developer_mode_unknown_carries_on(rig):
    rig.devices(device(devmode=None))  # no details.json: the shim's details call fails
    r = rig.run()
    assert r.returncode == 0, r.stderr
    assert "Could not read whether Developer Mode is on" in r.stdout
    assert rig.kinds() == ["build", "install", "launch"]


def test_one_device_builds_installs_and_launches_in_order(rig):
    r = rig.run()
    assert r.returncode == 0, r.stderr
    assert rig.kinds() == ["build", "install", "launch"]
    build = next(c for c in rig.calls() if c.startswith("xcodebuild"))
    for part in (
        "-scheme MidstoryiOS", f"-destination platform=iOS,id={PHONE_ID}", "-configuration Debug",
        f"DEVELOPMENT_TEAM={TEAM}", "CODE_SIGN_STYLE=Automatic", "-allowProvisioningUpdates", "-allowProvisioningDeviceRegistration", f"-derivedDataPath {rig.derived}",
    ):
        assert part in build, part
    install = next(c for c in rig.calls() if "device install app" in c)
    assert install.endswith(f"--device {PHONE_ID} {rig.derived}/Build/Products/Debug-iphoneos/Midstory.app")
    launch = next(c for c in rig.calls() if "device process launch" in c)
    assert launch.endswith(f"--device {PHONE_ID} org.midstory.Midstory.iphone")
    assert "VPN & Device Management" in r.stdout
    assert "Apple Watch" in r.stdout and "Developer Mode" in r.stdout


def test_no_launch(rig):
    r = rig.run("--no-launch")
    assert r.returncode == 0, r.stderr
    assert rig.kinds() == ["build", "install"]


def test_two_devices_without_device_lists_them_and_stops(rig):
    rig.devices(device(), device(identifier=PHONE2_ID, name="Spare Phone"))
    r = rig.run()
    assert r.returncode == 1
    assert "Example Phone" in r.stderr and "Spare Phone" in r.stderr and "--device" in r.stderr
    assert rig.kinds() == []


@pytest.mark.parametrize("pick", [PHONE2_ID, "Spare Phone"])
def test_device_flag_picks_one(rig, pick):
    rig.devices(device(), device(identifier=PHONE2_ID, name="Spare Phone"))
    r = rig.run("--device", pick)
    assert r.returncode == 0, r.stderr
    assert rig.kinds() == ["build", "install", "launch"]
    assert all(PHONE2_ID in c for c in rig.calls() if "device install app" in c or "device process launch" in c)
    assert PHONE_ID not in "\n".join(c for c in rig.calls() if c.startswith("xcodebuild"))


def test_device_flag_that_matches_nothing_lists_and_stops(rig):
    r = rig.run("--device", "nobody")
    assert r.returncode == 1 and "no iPhone matches" in r.stderr and "Example Phone" in r.stderr
    assert rig.kinds() == []


def test_a_failed_build_stops_before_install(rig):
    r = rig.run(extra_env={"SHIM_BUILD_ERROR": "error: Signing for Midstory requires a development team."})
    assert r.returncode == 1
    assert "build failed" in r.stderr
    assert rig.kinds() == ["build"]


def test_no_xcode_account_says_where_to_add_it(rig):
    r = rig.run(extra_env={"SHIM_BUILD_ERROR": "error: No Accounts: Add a new account in Accounts settings."})
    assert r.returncode == 1
    assert "Xcode, Settings, Accounts" in r.stderr
    assert rig.kinds() == ["build"]


def test_a_failed_launch_says_to_trust_the_developer(rig):
    r = rig.run(extra_env={"SHIM_LAUNCH_STATUS": "1"})
    assert r.returncode == 1
    assert "VPN & Device Management" in r.stderr
    assert rig.kinds() == ["build", "install", "launch"]


def test_dry_run_prints_each_step_and_changes_nothing(rig):
    r = rig.run("--dry-run")
    assert r.returncode == 0, r.stderr
    assert rig.kinds() == []
    for part in ("1. build:", "2. install:", "3. launch:", "-allowProvisioningUpdates", "devicectl device install app", "process launch"):
        assert part in r.stdout, part
    assert not rig.derived.exists()
    # only the read-only listing ran
    assert all("list devices" in c or "info details" in c for c in rig.calls())


def test_dry_run_with_no_launch_says_so(rig):
    r = rig.run("--dry-run", "--no-launch")
    assert r.returncode == 0 and "skipped (--no-launch)" in r.stdout


def test_newer_properties_shape_is_read(rig):
    """A device in the newer 'properties' layout, with no legacy keys: still found, paired and ready."""
    dev = {
        "identifier": PHONE_ID,
        "properties": {"name": "Example Phone", "deviceType": "iPhone", "pairingState": "paired", "developerModeStatus": "enabled"},
    }
    rig.devices(dev)
    r = rig.run("--dry-run")
    assert r.returncode == 0, r.stderr
    assert "Using Example Phone" in r.stdout
