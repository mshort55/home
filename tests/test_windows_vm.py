"""Synthetic Windows installer and fail-closed Proxmox lifecycle checks."""

import json
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest


@pytest.fixture
def settings(tmp_path):
    return {
        "vm": {
            "vmid": 201,
            "name": "win11",
            "username": "labadmin",
            "cores": 4,
            "memory_mib": 8192,
            "disk_gib": 100,
            "storage": "local-lvm",
            "iso_storage": "local",
            "bridge": "vmbr1",
            "vlan": 30,
            "mac": "02:77:00:00:c9:00",
            "address": "10.77.30.20/24",
            "gateway": "10.77.30.254",
            "dns": "10.77.30.254",
        },
        "media": {
            "windows_iso": str(tmp_path / "windows.iso"),
            "windows_sha256": "a" * 64,
            "virtio_iso": str(tmp_path / "virtio.iso"),
            "virtio_sha256": "b" * 64,
            "image_name": "Windows 11 Pro",
        },
        "password": "Synthetic<&>Only123!", # notsecret
    }


def test_local_account_answer_file_is_complete_and_escaped(load_module, settings):
    media = load_module("scripts/prepare-windows-media.py")
    media.validate(settings)
    xml = media.answer_file(settings)
    root = ET.fromstring(xml)  # noqa: S314 -- Generated XML, never untrusted input.
    ns = {"u": media.NS}
    account = root.find(".//u:LocalAccount", ns)
    assert account.find("u:Name", ns).text == "labadmin"
    assert account.find("u:Group", ns).text == "Administrators"
    assert account.find("u:Password/u:Value", ns).text == settings["password"]
    assert b"Synthetic&lt;&amp;&gt;Only123!" in xml
    assert root.find(".//u:HideOnlineAccountScreens", ns).text == "true"
    assert root.find(".//u:InstallTo/u:DiskID", ns).text == "0"
    assert root.find(".//u:InstallTo/u:PartitionID", ns).text == "3"
    assert root.find(".//u:MetaData/u:Value", ns).text == "Windows 11 Pro"
    assert root.find(".//u:DynamicUpdate/u:Enable", ns).text == "false"
    assert b"AutoLogon" not in xml and b"SkipMachineOOBE" not in xml and b"LabConfig" not in xml
    # The guest-agent MSI needs completed OOBE; it must not run during specialize
    # or depend on an interactive first login.
    assert root.find(".//u:RunSynchronousCommand", ns) is None
    assert root.find(".//u:FirstLogonCommands", ns) is None


@pytest.mark.parametrize(
    "section,key,value",
    [
        ("vm", "vmid", 200),
        ("vm", "vmid", True),
        ("vm", "disk_gib", 32),
        ("vm", "memory_mib", 2048),
        ("vm", "username", "Administrator"),
        ("vm", "name", "windows-computer-too-long"),
        ("vm", "mac", "ff:ff:ff:ff:ff:ff"),
        ("vm", "address", "10.77.30.254/24"),
        ("vm", "gateway", "10.88.30.254"),
        ("media", "image_name", "Windows 11 Home"),
        ("media", "windows_sha256", "not-a-hash"),
    ],
)
def test_reject_bad_install_inputs(load_module, settings, section, key, value):
    module = load_module("scripts/prepare-windows-media.py")
    settings[section][key] = value
    with pytest.raises(ValueError):
        module.validate(settings)


@pytest.mark.parametrize("password", ["short", "a" * 20, "Synthetic123!\nsecret"])
def test_reject_bad_local_password(load_module, settings, password):
    module = load_module("scripts/prepare-windows-media.py")
    settings["password"] = password
    with pytest.raises(ValueError):
        module.validate(settings)


@pytest.fixture
def media_build(load_module, settings, tmp_path, monkeypatch):
    module = load_module("scripts/prepare-windows-media.py")
    for kind in ["windows", "virtio"]:
        path = Path(settings["media"][kind + "_iso"])
        path.write_bytes(kind.encode())
        settings["media"][kind + "_sha256"] = module.digest(path)
    scripts = Path(__file__).resolve().parent.parent / "roles/windows_vm/files"
    commands = []

    def run(argv):
        commands.append(argv)
        if argv[0] == "7z":
            tree = Path(argv[3][2:])
            for name in ["sources/boot.wim", "efi/microsoft/boot/efisys_noprompt.bin"]:
                path = tree / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"synthetic")
        elif "-extract" in argv:
            path = Path(argv[-1])
            if path.suffix == ".msi":
                path.write_bytes(b"synthetic")
            else:
                path.mkdir(parents=True)
                (path / "driver.inf").write_text("synthetic")
        elif "mkisofs" in argv:
            tree = Path(argv[-1])
            assert (tree / "Autounattend.xml").read_bytes() == module.answer_file(settings)
            assert (tree / "sources/$OEM$/$$/Setup/Scripts/Bootstrap.ps1").is_file()
            hook = (tree / "sources/$OEM$/$$/Setup/Scripts/SetupComplete.cmd").read_bytes()
            assert b'-File "%~dp0Bootstrap.ps1"\r\n' in hook
            assert b"exit /b %errorlevel%\r\n" in hook
            assert "efisys_noprompt.bin" in argv[argv.index("-e") + 1]
            Path(argv[argv.index("-o") + 1]).write_bytes(b"synthetic-remastered-iso")
        else:
            raise AssertionError(argv)

    monkeypatch.setattr(module, "run", run)
    monkeypatch.setattr(module.shutil, "which", lambda name: "/usr/bin/" + name)
    return module, scripts, tmp_path / "private", commands


def test_media_plan_build_reuse_and_credential_change(media_build, settings):
    module, scripts, directory, commands = media_build
    assert module.build(settings, directory, scripts, plan=True)["changed"]
    assert not directory.exists() and not commands
    assert module.build(settings, directory, scripts)["changed"]
    assert (directory / "install.iso").stat().st_mode & 0o777 == 0o600
    assert (directory / "manifest.json").stat().st_mode & 0o777 == 0o600
    assert settings["password"] not in (directory / "manifest.json").read_text()
    assert not list(directory.glob("build-*"))
    commands.clear()
    assert not module.build(settings, directory, scripts)["changed"]
    assert not commands
    settings["password"] += "new"
    with pytest.raises(ValueError, match="Prepared media changed"):
        module.build(settings, directory, scripts)


def test_corrupt_source_rejected_before_writes(media_build, settings):
    module, scripts, directory, commands = media_build
    Path(settings["media"]["windows_iso"]).write_bytes(b"corrupted")
    with pytest.raises(ValueError, match="checksum"):
        module.build(settings, directory, scripts)
    assert not directory.exists() and not commands


def test_setup_complete_change_cannot_reuse_an_installation_seed(media_build, settings, tmp_path):
    module, scripts, directory, _ = media_build
    staged = tmp_path / "scripts"
    staged.mkdir()
    for name in ["Bootstrap.ps1", "SetupComplete.cmd"]:
        (staged / name).write_bytes((scripts / name).read_bytes())
    module.build(settings, directory, staged)
    hook = staged / "SetupComplete.cmd"
    hook.write_text(hook.read_text() + "rem changed hook\n")
    with pytest.raises(ValueError, match="Prepared media changed"):
        module.build(settings, directory, staged)


def test_corrupt_output_and_symlink_rejected(media_build, settings, tmp_path):
    module, scripts, directory, _ = media_build
    module.build(settings, directory, scripts)
    (directory / "install.iso").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Prepared media changed"):
        module.build(settings, directory, scripts)
    link = tmp_path / "link"
    link.symlink_to(directory, target_is_directory=True)
    with pytest.raises(ValueError, match="Unprotected"):
        module.build(settings, link, scripts)


@pytest.fixture
def guest(load_module, settings, tmp_path, monkeypatch):
    module = load_module("scripts/provision-windows-vm.py")
    manifest = {"version": 1, "allocation": settings["vm"], "identity": "a" * 64, "iso_sha256": "b" * 64}
    vm = settings["vm"]
    config = module.expected_config(vm, manifest) | {
        "sata0": "local-lvm:vm-201-disk-0,size=100G,discard=on",
        "efidisk0": "local-lvm:vm-201-disk-1,efitype=4m,pre-enrolled-keys=1,size=4M",
        "tpmstate0": "local-lvm:vm-201-disk-2,version=v2.0,size=4M",
        "ide2": "none,media=cdrom",
        "net0": module.network(vm),
        "boot": "order=sata0",
    }
    state = {
        "resources": [{"vmid": 201, "node": "pve01", "type": "qemu"}],
        "config": config,
        "pending": [],
        "status": "running",
    }
    directory = tmp_path / "record"
    directory.mkdir(mode=0o700)
    module.save(directory, manifest, "complete")
    monkeypatch.setattr(module.os, "geteuid", lambda: 0)

    # Files are owned by the test user, but keep the actual protection/type checks.
    def protected(path, directory=False):
        if path.is_symlink() or (path.exists() and path.stat().st_mode & 0o777 != (0o700 if directory else 0o600)):
            raise ValueError("Unprotected test artifact")

    monkeypatch.setattr(module, "protected", protected)

    def read(route, *args):
        if route == "/cluster/resources":
            return state["resources"]
        if route.endswith("/config"):
            return state["config"]
        if route.endswith("/pending"):
            return state["pending"]
        if route.endswith("/status/current"):
            return {"status": state["status"]}
        raise AssertionError(route)

    monkeypatch.setattr(module, "read", read)
    return module, manifest, directory, state


def test_completed_create_preserves_stopped_vm_without_media_or_commands(guest):
    module, manifest, directory, state = guest
    state["status"] = "stopped"
    result = module.provision(manifest, "pve01", directory, "probe", "create")
    assert not result["changed"] and result["status"] == "stopped"


@pytest.mark.parametrize(
    "drift",
    [
        "foreign_node",
        "foreign_type",
        "no_record",
        "removed_vm",
        "changed_allocation",
        "pending",
        "extra_disk",
        "extra_nic",
        "foreign_disk",
        "no_tpm",
        "no_secureboot",
        "changed_boot",
        "wrong_mac",
        "wrong_memory",
        "passthrough",
    ],
)
def test_drift_fails_without_mutations(guest, drift):
    module, manifest, directory, state = guest
    if drift == "foreign_node":
        state["resources"][0]["node"] = "pve02"
    elif drift == "foreign_type":
        state["resources"][0]["type"] = "lxc"
    elif drift == "no_record":
        (directory / "intent.json").unlink()
    elif drift == "removed_vm":
        state["resources"] = []
    elif drift == "changed_allocation":
        manifest["allocation"]["username"] = "someoneelse"
    elif drift == "pending":
        state["pending"] = [{"key": "boot", "pending": "order=ide2"}]
    else:
        changes = {
            "extra_disk": ("sata1", "local-lvm:vm-201-disk-9,size=100G"),
            "extra_nic": ("net1", "virtio=02:77:00:00:00:01,bridge=vmbr0"),
            "foreign_disk": ("sata0", "local-lvm:vm-202-disk-0,size=100G"),
            "no_tpm": ("tpmstate0", "local-lvm:vm-201-disk-2,version=v1.2,size=4M"),
            "no_secureboot": ("efidisk0", "local-lvm:vm-201-disk-1,efitype=4m,size=4M"),
            "changed_boot": ("boot", "order=ide2"),
            "wrong_mac": ("net0", "virtio=02:00:00:00:00:01"),
            "wrong_memory": ("memory", 4096),
            "passthrough": ("hostpci0", "00:01.0"),
        }
        key, value = changes[drift]
        state["config"][key] = value
    with pytest.raises(ValueError):
        module.provision(manifest, "pve01", directory, "probe", "create")


def test_verify_requires_completed_local_account_probe(guest, monkeypatch):
    module, manifest, directory, _ = guest
    monkeypatch.setattr(module, "guest_ready", lambda *args: False)
    with pytest.raises(ValueError, match="independently verified"):
        module.provision(manifest, "pve01", directory, "probe", "verify")
    monkeypatch.setattr(module, "guest_ready", lambda *args: True)
    assert not module.provision(manifest, "pve01", directory, "probe", "verify")["changed"]


def test_running_install_resumes_without_disk_creation_and_ejects_after_verify(guest, monkeypatch, tmp_path):
    module, manifest, directory, state = guest
    module.save(directory, manifest, "installing")
    state["config"].update(
        boot="order=sata0;ide2",
        ide2=module.volume_id(manifest) + ",media=cdrom",
        net0=module.network(manifest["allocation"], True),
    )
    iso = tmp_path / "remote.iso"
    iso.write_bytes(b"synthetic")
    iso.chmod(0o600)
    monkeypatch.setattr(module, "digest", lambda path: manifest["iso_sha256"])
    commands = []

    def run(*argv, **kwargs):
        commands.append(argv)
        if argv[:2] == ("pvesm", "path"):
            return SimpleNamespace(stdout=str(iso))
        if argv[:2] == ("qm", "shutdown"):
            state["status"] = "stopped"
        elif argv[:2] == ("qm", "set"):
            state["config"].update(
                boot="order=sata0", ide2="none,media=cdrom", net0=module.network(manifest["allocation"])
            )
        elif argv[:2] == ("qm", "start"):
            state["status"] = "running"
        else:
            raise AssertionError(argv)
        return SimpleNamespace(stdout="")

    monkeypatch.setattr(module, "run", run)
    monkeypatch.setattr(module, "guest_ready", lambda *args: True)
    assert module.provision(manifest, "pve01", directory, "probe", "create")["changed"]
    assert json.loads((directory / "intent.json").read_text())["phase"] == "complete"
    assert not iso.exists()
    assert not any(command[:2] == ("qm", "create") for command in commands)


def test_stopped_install_is_never_automatically_rebooted(guest, monkeypatch, tmp_path):
    module, manifest, directory, state = guest
    module.save(directory, manifest, "installing")
    state["status"] = "stopped"
    iso = tmp_path / "remote.iso"
    iso.write_bytes(b"synthetic")
    iso.chmod(0o600)
    monkeypatch.setattr(module, "digest", lambda path: manifest["iso_sha256"])

    def run(*argv, **kwargs):
        assert argv[:2] == ("pvesm", "path")
        return SimpleNamespace(stdout=str(iso))

    monkeypatch.setattr(module, "run", run)
    with pytest.raises(ValueError, match="Interrupted installation is stopped"):
        module.provision(manifest, "pve01", directory, "probe", "create")


def test_guest_probe_checks_exit_code_and_marker(load_module, monkeypatch):
    module = load_module("scripts/provision-windows-vm.py")
    for data, expected in [
        ({"exited": 1, "exitcode": 1, "out-data": "WINDOWS_LOCAL_ACCOUNT_READY"}, False),
        ({"exited": 1, "exitcode": 0, "out-data": "still installing"}, False),
        ({"exited": 1, "exitcode": 0, "out-data": "WINDOWS_LOCAL_ACCOUNT_READY"}, True),
    ]:
        monkeypatch.setattr(
            module, "run", lambda *args, data=data, **kwargs: SimpleNamespace(returncode=0, stdout=json.dumps(data))
        )
        assert module.guest_ready("201", "probe") is expected


def test_proxmox_media_size_and_mac_case_are_not_drift(guest):
    module, manifest, directory, state = guest
    module.save(directory, manifest, "installing")
    state["config"].update(
        boot="order=sata0;ide2",
        ide2=module.volume_id(manifest) + ",media=cdrom,size=7000000K",
        net0=module.network(manifest["allocation"], True).replace("c9", "C9"),
    )
    assert module.inspect(manifest, "pve01", directory)["phase"] == "installing"
    state["config"]["ide2"] = "local:iso/foreign.iso,media=cdrom,size=7000000K"
    with pytest.raises(ValueError, match="boot or network"):
        module.inspect(manifest, "pve01", directory)


def test_windows_machine_version_is_pinned_before_boot_and_checked_afterwards(guest):
    module, manifest, directory, state = guest
    module.save(directory, manifest, "allocated")
    state["status"] = "stopped"
    state["config"]["machine"] = "pc-q35-11.0+pve2"
    current = module.inspect(manifest, "pve01", directory)
    assert current["machine"] == "pc-q35-11.0+pve2"
    module.save(directory, manifest, "installing", current["machine"])
    module.save(directory, manifest, "complete")
    assert module.inspect(manifest, "pve01", directory)["phase"] == "complete"
    state["config"]["machine"] = "pc-q35-10.1+pve1"
    with pytest.raises(ValueError, match="hardware drift: machine"):
        module.inspect(manifest, "pve01", directory)


def test_unrecorded_machine_version_is_not_adopted_after_installation(guest):
    module, manifest, directory, state = guest
    state["config"]["machine"] = "pc-q35-11.0+pve2"
    with pytest.raises(ValueError, match="hardware drift: machine"):
        module.inspect(manifest, "pve01", directory)


@pytest.mark.parametrize(
    "problem", [None, "disk_space", "iso_space", "ram", "bridge", "bridge_down", "bridge_ip", "unavailable"]
)
def test_new_allocation_preflight_checks_host_headroom(guest, monkeypatch, problem):
    module, manifest, directory, _ = guest
    (directory / "intent.json").unlink()
    storage = [
        {"storage": "local-lvm", "active": 1, "content": "images", "avail": 200 * 1024**3},
        {"storage": "local", "active": 1, "content": "iso", "avail": 50 * 1024**3},
    ]
    memory = 64 * 1024**3
    bridge = {
        "ifname": "vmbr1",
        "flags": ["UP"],
        "addr_info": [],
        "linkinfo": {"info_kind": "bridge", "info_data": {"vlan_filtering": 1}},
    }
    if problem == "disk_space":
        storage[0]["avail"] = 10 * 1024**3
    elif problem == "iso_space":
        storage[1]["avail"] = 0
    elif problem == "ram":
        memory = 12 * 1024**3
    elif problem == "bridge":
        bridge["linkinfo"]["info_data"]["vlan_filtering"] = 0
    elif problem == "bridge_down":
        bridge["flags"] = []
    elif problem == "bridge_ip":
        bridge["addr_info"] = [{"family": "inet", "local": "10.55.10.10"}]
    elif problem == "unavailable":
        storage[0]["active"] = 0

    def read(route, *args):
        return {
            "/cluster/resources": [],
            "/nodes/pve01/storage": storage,
            "/nodes/pve01/status": {"memory": {"total": memory}},
        }[route]

    monkeypatch.setattr(module, "read", read)

    def run(*argv, **kwargs):
        assert argv == ("ip", "-j", "-d", "address", "show", "vmbr1")
        return SimpleNamespace(stdout=json.dumps([bridge]))

    monkeypatch.setattr(module, "run", run)
    if problem:
        with pytest.raises(ValueError):
            module.provision(manifest, "pve01", directory, "probe", "plan")
    else:
        assert module.provision(manifest, "pve01", directory, "probe", "plan")["phase"] == "absent"
    assert not (directory / "intent.json").exists()


def test_first_creation_records_intent_before_allocation_and_keeps_network_disconnected(guest, monkeypatch, tmp_path):
    module, manifest, directory, _ = guest
    (directory / "intent.json").unlink()
    iso = tmp_path / "installer.iso"
    iso.write_bytes(b"synthetic")
    iso.chmod(0o600)
    current = {"exists": False, "phase": "absent", "status": "absent"}
    commands = []
    monkeypatch.setattr(module, "inspect", lambda *args: dict(current))
    monkeypatch.setattr(module, "digest", lambda path: manifest["iso_sha256"])
    monkeypatch.setattr(module, "validate_config", lambda *args: None)
    monkeypatch.setattr(module, "read", lambda *args: {"status": "stopped"})
    probes = iter([False, True, True])
    monkeypatch.setattr(module, "guest_ready", lambda *args: next(probes))
    monkeypatch.setattr(module.time, "sleep", lambda delay: None)

    def run(*argv, **kwargs):
        commands.append(argv)
        if argv[:2] == ("pvesm", "path"):
            return SimpleNamespace(stdout=str(iso))
        phase = json.loads((directory / "intent.json").read_text())["phase"]
        if argv[:2] == ("qm", "create"):
            assert phase == "allocated"
            assert argv[argv.index("--sata0") + 1] == "local-lvm:100,discard=on"
            assert argv[argv.index("--net0") + 1].endswith("link_down=1")
            assert argv[argv.index("--boot") + 1] == "order=sata0;ide2"
            current.update(exists=True, phase="allocated", status="stopped")
        elif argv[:2] == ("qm", "start") and phase != "complete":
            assert phase == "installing"
            current.update(phase="installing", status="running")
        return SimpleNamespace(stdout="")

    monkeypatch.setattr(module, "run", run)
    assert module.provision(manifest, "pve01", directory, "probe", "create")["phase"] == "complete"
    assert len([argv for argv in commands if argv[:2] == ("qm", "create")]) == 1
    assert not iso.exists()
