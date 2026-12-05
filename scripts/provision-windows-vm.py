"""Guard and provision one owned Windows VM through local Proxmox commands over SSH."""

from __future__ import annotations

import argparse
import base64
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path


def run(*argv, check=True):
    return subprocess.run(argv, check=check, capture_output=True, text=True, timeout=300)  # noqa: S603 -- Administrative argv without shell expansion.


def read(route, *arguments):
    return json.loads(run("pvesh", "get", route, *arguments, "--output-format", "json").stdout)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def protected(path, directory=False):
    if path.is_symlink() or (
        path.exists()
        and (
            path.stat().st_uid != 0
            or path.stat().st_mode & 0o777 != (0o700 if directory else 0o600)
            or (not path.is_dir() if directory else not path.is_file())
        )
    ):
        raise ValueError("Unprotected Windows ownership record or media")


def properties(value):
    return dict(item.split("=", 1) for item in str(value).split(",") if "=" in item)


def network(vm, disconnected=False):
    return f"virtio={vm['mac']},bridge={vm['bridge']},tag={vm['vlan']}" + (",link_down=1" if disconnected else "")


def volume_id(manifest):
    vm = manifest["allocation"]
    return f"{vm['iso_storage']}:iso/home-windows-{vm['vmid']}-{manifest['iso_sha256']}.iso"


def expected_config(vm, manifest):
    return {
        "name": vm["name"],
        "description": "home-windows:" + manifest["identity"],
        "cores": vm["cores"],
        "memory": vm["memory_mib"],
        "sockets": 1,
        "balloon": 0,
        "bios": "ovmf",
        "machine": "q35",
        "ostype": "win11",
        "cpu": "host",
        "onboot": 0,
        "scsihw": "virtio-scsi-single",
        "agent": "enabled=1",
        "vga": "std",
    }


def validate_config(config, pending, vm, manifest, phase, machine=None):
    if any("pending" in item or item.get("delete") for item in pending) or config.get("lock"):
        raise ValueError("VM has pending changes or a Proxmox lock")
    for key, value in expected_config(vm, manifest).items():
        if key == "machine" and machine is not None:
            value = machine
        actual = config.get(key, 0 if key == "onboot" else None)
        # qm create pins Windows guests to a versioned q35 machine. Accept that
        # expansion only before the first boot, then retain its exact value.
        if (
            key == "machine"
            and machine is None
            and phase == "allocated"
            and re.fullmatch(r"pc-q35-[0-9]+\.[0-9]+(?:\.[0-9]+)?(?:\+pve[0-9]+)?", str(actual))
        ):
            continue
        if key == "agent" and str(actual) == "1":
            continue
        if isinstance(actual, bool) or str(actual) != str(value):
            raise ValueError(f"Owned Windows hardware drift: {key}")
    allowed = {"net0", "sata0", "ide2", "scsihw", "efidisk0", "tpmstate0"}
    for key in config:
        if (
            key.startswith(
                ("net", "sata", "scsi", "ide", "virtio", "efidisk", "tpmstate", "hostpci", "usb", "unused", "args")
            )
            and key not in allowed
        ):
            raise ValueError("Unexpected disk, NIC, passthrough or custom VM arguments")
    media = str(config.get("ide2", ""))
    media_volume = media.split(",")[0]
    media_flags = properties(media)
    media_flags.pop("size", None)  # Proxmox adds the measured ISO size on creation.
    if media_flags != {"media": "cdrom"}:
        raise ValueError("Unexpected installer drive options")
    boot = config.get("boot")
    nic = properties(config.get("net0", ""))
    if "virtio" in nic:
        nic["virtio"] = nic["virtio"].lower()
    if phase == "complete":
        if boot != "order=sata0" or media_volume != "none" or nic != properties(network(vm)):
            raise ValueError("Completed guest boot or network drift")
    elif (boot, media_volume, nic) not in [
        ("order=sata0;ide2", volume_id(manifest), properties(network(vm, True))),
        ("order=sata0", "none", properties(network(vm))),
    ]:
        raise ValueError("Unexpected installation boot or network state")
    for key in ["sata0", "efidisk0", "tpmstate0"]:
        value = str(config.get(key, ""))
        volume = value.split(",")[0]
        pattern = re.escape(vm["storage"]) + rf":(?:{vm['vmid']}/)?vm-{vm['vmid']}-disk-[0-9]+(?:\.(?:qcow2|raw))?"
        if not re.fullmatch(pattern, volume):
            raise ValueError("Missing or foreign Windows disk")
        flags = properties(value)
        expected = {
            "sata0": {"size": f"{vm['disk_gib']}G"},
            "efidisk0": {"efitype": "4m", "pre-enrolled-keys": "1"},
            "tpmstate0": {"version": "v2.0"},
        }[key]
        if any(flags.get(name) != wanted for name, wanted in expected.items()):
            raise ValueError(f"Windows disk properties differ: {key}")


def inspect(manifest, node, directory):
    vm = manifest["allocation"]
    vmid = vm["vmid"]
    if type(vmid) is not int or not 201 <= vmid <= 999999999:
        raise ValueError("Windows VM IDs must be at least 201")
    if manifest.get("version") != 1 or any(
        not re.fullmatch(r"[0-9a-f]{64}", manifest[key]) for key in ["identity", "iso_sha256"]
    ):
        raise ValueError("Invalid prepared media manifest")
    protected(directory, True)
    record = directory / "intent.json"
    protected(record)
    previous = json.loads(record.read_text()) if record.exists() else None
    if previous and (
        previous.get("manifest") != manifest or previous.get("phase") not in {"allocated", "installing", "complete"}
    ):
        raise ValueError("Windows allocation or prepared media differs from recorded ownership")
    resources = read("/cluster/resources", "--type", "vm")
    matches = [item for item in resources if item["vmid"] == vmid]
    if matches and (len(matches) != 1 or matches[0]["node"] != node or matches[0]["type"] != "qemu" or not previous):
        raise ValueError("VM ID belongs to another workload; refusing adoption")
    if previous and not matches:
        raise ValueError("Recorded VM is missing; inspect the interrupted creation, never automatically recreate")
    if matches:
        route = f"/nodes/{node}/qemu/{vmid}"
        config = read(route + "/config", "--current", "1")
        validate_config(config, read(route + "/pending"), vm, manifest, previous["phase"], previous.get("machine"))
        status = read(route + "/status/current")["status"]
        if status not in {"running", "stopped"}:
            raise ValueError("Unexpected Windows power state")
        return {"exists": True, "phase": previous["phase"], "status": status, "machine": config["machine"]}
    # Host-side checks before any disk allocation. Existing host network policy is never changed.
    storage = read(f"/nodes/{node}/storage")
    for key, content in [("storage", "images"), ("iso_storage", "iso")]:
        selected = [item for item in storage if item["storage"] == vm[key]]
        if (
            len(selected) != 1
            or not selected[0].get("active")
            or content not in selected[0].get("content", "").split(",")
        ):
            raise ValueError("Required Proxmox storage is unavailable")
        required = (vm["disk_gib"] + 8) * 1024**3 if content == "images" else 12 * 1024**3
        if selected[0]["avail"] < required:
            raise ValueError("Insufficient storage headroom")
    memory = sum(item.get("maxmem", 0) for item in resources if item.get("node") == node)
    host = read(f"/nodes/{node}/status")
    if memory + vm["memory_mib"] * 1024**2 > host["memory"]["total"] - 8 * 1024**3:
        raise ValueError("Guest allocation must leave at least 8 GiB RAM for the host")
    # Proxmox's configuration API omits bridges defined in interfaces.d on some
    # releases. Inspect the actual kernel bridge, as the other guest guards do.
    bridges = json.loads(run("ip", "-j", "-d", "address", "show", vm["bridge"]).stdout)
    selected = [item for item in bridges if item["ifname"] == vm["bridge"]]
    if (
        len(selected) != 1
        or "UP" not in selected[0].get("flags", [])
        or selected[0].get("addr_info")
        or selected[0].get("linkinfo", {}).get("info_kind") != "bridge"
        or not selected[0].get("linkinfo", {}).get("info_data", {}).get("vlan_filtering")
    ):
        raise ValueError("Require an active VLAN-aware guest bridge")
    return {"exists": False, "phase": "absent", "status": "absent"}


def save(directory, manifest, phase, machine=None):
    temporary = directory / "intent.tmp"
    protected(temporary)
    record = directory / "intent.json"
    if machine is None and record.exists():
        machine = json.loads(record.read_text()).get("machine")
    content = {"manifest": manifest, "phase": phase}
    if machine is not None:
        content["machine"] = machine
    temporary.write_text(json.dumps(content, indent=2) + "\n")
    temporary.chmod(0o600)
    temporary.replace(directory / "intent.json")


def guest_ready(vmid, script):
    encoded = base64.b64encode(script.encode("utf-16le")).decode()
    result = run(
        "qm",
        "guest",
        "exec",
        str(vmid),
        "--timeout",
        "120",
        "--",
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-EncodedCommand",
        encoded,
        check=False,
    )
    if result.returncode:
        return False
    data = json.loads(result.stdout)
    return (
        data.get("exited") == 1
        and data.get("exitcode") == 0
        and "WINDOWS_LOCAL_ACCOUNT_READY" in data.get("out-data", "")
    )


def provision(manifest, node, directory, verify_script, operation):
    current = inspect(manifest, node, directory)
    vm = manifest["allocation"]
    vmid = str(vm["vmid"])
    allocation_bytes = base64.b64encode(json.dumps(vm).encode()).decode()
    verify_script = (
        "$ExpectedAllocation = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('"
        + allocation_bytes
        + "')) | ConvertFrom-Json\n"
        + verify_script
    )
    if operation == "plan":
        return {**current, "changed": current["phase"] != "complete", "volume": volume_id(manifest)}
    if operation == "verify":
        if current["phase"] != "complete" or current["status"] != "running" or not guest_ready(vmid, verify_script):
            raise ValueError("Windows must be running, completed and independently verified through the guest agent")
        return {**current, "changed": False}
    if current["phase"] == "complete":
        return {**current, "changed": False}
    media_path = Path(run("pvesm", "path", volume_id(manifest)).stdout.strip())
    protected(media_path)
    if not media_path.is_file() or digest(media_path) != manifest["iso_sha256"]:
        raise ValueError("Staged Windows installation media is missing or changed")
    if not current["exists"]:
        # Persist intent before allocating anything. Failed partial creation requires inspection.
        save(directory, manifest, "allocated")
        argv = ["qm", "create", vmid]
        for key, value in expected_config(vm, manifest).items():
            argv.extend(["--" + key, str(value)])
        argv.extend(
            [
                "--sata0",
                f"{vm['storage']}:{vm['disk_gib']},discard=on",
                "--efidisk0",
                f"{vm['storage']}:1,efitype=4m,pre-enrolled-keys=1",
                "--tpmstate0",
                f"{vm['storage']}:1,version=v2.0",
                "--ide2",
                volume_id(manifest) + ",media=cdrom",
                "--net0",
                network(vm, True),
                "--boot",
                "order=sata0;ide2",
            ]
        )
        run(*argv)
        current = inspect(manifest, node, directory)
    if current["phase"] == "allocated":
        if current["status"] != "stopped":
            raise ValueError("Unrecorded first boot; inspect before resuming")
        save(directory, manifest, "installing", current.get("machine", "q35"))
        run("qm", "start", vmid)
    elif current["status"] != "running":
        raise ValueError("Interrupted installation is stopped; inspect it and explicitly start it before resuming")
    deadline = time.monotonic() + 3600
    while not guest_ready(vmid, verify_script):
        if time.monotonic() >= deadline:
            raise ValueError(
                "Windows installation timed out; inspect its console and rerun to resume without reinstalling"
            )
        time.sleep(20)
    inspect(manifest, node, directory)
    # Remove cached answer files only after OOBE has consumed the local-account credential.
    cleanup = r"""$ErrorActionPreference='Stop'; try {
        @('C:\Windows\Panther\unattend.xml', 'C:\Windows\Panther\Autounattend.xml',
          'C:\Windows\Panther\Unattend\unattend.xml', 'C:\Windows\System32\Sysprep\unattend.xml') |
            ForEach-Object { if (Test-Path $_) { Remove-Item -LiteralPath $_ -Force } }
        Write-Output 'WINDOWS_LOCAL_ACCOUNT_READY'; exit 0
    } catch { exit 1 }"""
    if not guest_ready(vmid, cleanup):
        raise ValueError("Guest answer-file cleanup failed")
    # Apply final boot and NIC settings while stopped so none can remain pending.
    run("qm", "shutdown", vmid, "--timeout", "180")
    if read(f"/nodes/{node}/qemu/{vmid}/status/current")["status"] != "stopped":
        raise ValueError("Windows did not shut down cleanly; no final boot changes were made")
    run("qm", "set", vmid, "--boot", "order=sata0", "--ide2", "none,media=cdrom", "--net0", network(vm))
    validate_config(
        read(f"/nodes/{node}/qemu/{vmid}/config", "--current", "1"),
        read(f"/nodes/{node}/qemu/{vmid}/pending"),
        vm,
        manifest,
        "complete",
        current.get("machine"),
    )
    save(directory, manifest, "complete")
    media_path.unlink()
    run("qm", "start", vmid)
    return {"changed": True, "phase": "complete", "status": "running"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["plan", "create", "verify"])
    parser.add_argument("node")
    args = parser.parse_args()
    if os.geteuid() != 0 or run("hostname", "-s").stdout.strip() != args.node:
        raise ValueError("Expected root on the selected Proxmox node")
    payload = json.load(sys.stdin)
    manifest = payload["manifest"]
    vmid = manifest["allocation"]["vmid"]
    if type(vmid) is not int or not 201 <= vmid <= 999999999:
        raise ValueError("Invalid Windows VM ID")
    directory = Path(f"/var/lib/home-automation/windows-{vmid}")
    os.umask(0o077)
    if args.operation == "create":
        protected(directory, True)
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        protected(directory / "operation.lock")
        with (directory / "operation.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = provision(manifest, args.node, directory, payload["verify_script"], args.operation)
    else:
        result = provision(manifest, args.node, directory, payload["verify_script"], args.operation)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
