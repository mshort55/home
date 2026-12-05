"""Build private, checksum-pinned Windows 11 UEFI installation media on Linux/macOS."""

from __future__ import annotations

import argparse
import hashlib
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

NS = "urn:schemas-microsoft-com:unattend"
WCM = "http://schemas.microsoft.com/WMIConfig/2002/State"
ET.register_namespace("", NS)
ET.register_namespace("wcm", WCM)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def protect(path, directory=False):
    if path.is_symlink() or (
        path.exists()
        and (
            path.stat().st_uid != os.getuid()
            or path.stat().st_mode & 0o777 != (0o700 if directory else 0o600)
            or (not path.is_dir() if directory else not path.is_file())
        )
    ):
        raise ValueError("Unprotected or unexpected Windows media artifact")


def validate(settings):
    vm = settings["vm"]
    for key, low, high in [
        ("vmid", 201, 999999999),
        ("cores", 2, 64),
        ("memory_mib", 4096, 65536),
        ("disk_gib", 64, 2048),
        ("vlan", 1, 4094),
    ]:
        if type(vm[key]) is not int or not low <= vm[key] <= high:
            raise ValueError(f"Invalid Windows allocation: {key}")
    for key, pattern in {
        "name": r"[a-zA-Z][a-zA-Z0-9-]{0,14}",
        "username": r"[a-zA-Z][a-zA-Z0-9_-]{0,19}",
        "storage": r"[a-zA-Z][a-zA-Z0-9_-]*",
        "iso_storage": r"[a-zA-Z][a-zA-Z0-9_-]*",
        "bridge": r"vmbr[0-9]+",
        "mac": r"02:(?:[0-9a-f]{2}:){4}[0-9a-f]{2}",
    }.items():
        if not re.fullmatch(pattern, vm[key]):
            raise ValueError(f"Invalid Windows allocation: {key}")
    if vm["username"].lower() in {"administrator", "guest", "defaultaccount", "wdagutilityaccount"}:
        raise ValueError("Use a named local administrator account")
    interface = ipaddress.IPv4Interface(vm["address"])
    gateway = ipaddress.IPv4Address(vm["gateway"])
    ipaddress.IPv4Address(vm["dns"])
    if gateway not in interface.network or interface.ip in {
        gateway,
        interface.network.network_address,
        interface.network.broadcast_address,
    }:
        raise ValueError("Invalid static Windows network allocation")
    media = settings["media"]
    if media["image_name"] != "Windows 11 Pro":
        raise ValueError("This workflow supports the English x64 Windows 11 Pro image")
    for key in ["windows_sha256", "virtio_sha256"]:
        if not re.fullmatch(r"[0-9a-f]{64}", media[key]):
            raise ValueError("Supply the independently verified ISO SHA-256 values")
    password = settings["password"]
    if not isinstance(password, str) or not 14 <= len(password) <= 128 or any(ord(c) < 32 for c in password):
        raise ValueError("Use a local account password of 14 to 128 characters without control characters")
    if sum(bool(re.search(pattern, password)) for pattern in [r"[A-Z]", r"[a-z]", r"[0-9]", r"[^a-zA-Z0-9]"]) < 3:
        raise ValueError("Local account password must include at least three character classes")


def child(parent, tag, text=None, **attributes):
    node = ET.SubElement(parent, f"{{{NS}}}{tag}", attributes)
    if text is not None:
        node.text = str(text)
    return node


def component(parent, name):
    return child(
        parent,
        "component",
        name=name,
        processorArchitecture="amd64",
        publicKeyToken="31bf3856ad364e35",
        language="neutral",
        versionScope="nonSxS",
    )


def answer_file(settings):
    """Use documented OOBE account settings; never auto-logon or bypass TPM/Secure Boot."""
    root = ET.Element(f"{{{NS}}}unattend")
    pe = child(root, "settings", **{"pass": "windowsPE"})
    intl = component(pe, "Microsoft-Windows-International-Core-WinPE")
    child(child(intl, "SetupUILanguage"), "UILanguage", "en-US")
    for key in ["InputLocale", "SystemLocale", "UILanguage", "UserLocale"]:
        child(intl, key, "en-US")
    setup = component(pe, "Microsoft-Windows-Setup")
    child(child(setup, "DynamicUpdate"), "Enable", "false")
    disks = child(setup, "DiskConfiguration")
    disk = child(disks, "Disk", **{f"{{{WCM}}}action": "add"})
    child(disk, "DiskID", 0)
    child(disk, "WillWipeDisk", "true")
    partitions = child(disk, "CreatePartitions")
    # EFI, MSR, Windows. A recovery partition is deliberately outside this minimal layout.
    for order, kind, size in [(1, "EFI", 260), (2, "MSR", 16), (3, "Primary", None)]:
        part = child(partitions, "CreatePartition", **{f"{{{WCM}}}action": "add"})
        child(part, "Order", order)
        child(part, "Type", kind)
        child(part, "Size" if size else "Extend", size if size else "true")
    modify = child(disk, "ModifyPartitions")
    for order, number, fmt, label in [(1, 1, "FAT32", "System"), (2, 3, "NTFS", "Windows")]:
        part = child(modify, "ModifyPartition", **{f"{{{WCM}}}action": "add"})
        for key, value in [("Order", order), ("PartitionID", number), ("Format", fmt), ("Label", label)]:
            child(part, key, value)
        if number == 3:
            child(part, "Letter", "C")
    child(disks, "WillShowUI", "OnError")
    image = child(child(setup, "ImageInstall"), "OSImage")
    metadata = child(child(image, "InstallFrom"), "MetaData", **{f"{{{WCM}}}action": "add"})
    child(metadata, "Key", "/IMAGE/NAME")
    child(metadata, "Value", settings["media"]["image_name"])
    install = child(image, "InstallTo")
    child(install, "DiskID", 0)
    child(install, "PartitionID", 3)
    child(image, "WillShowUI", "OnError")
    user = child(setup, "UserData")
    child(user, "AcceptEula", "true")
    child(user, "FullName", settings["vm"]["username"])
    child(child(user, "ProductKey"), "WillShowUI", "Never")
    specialize = child(root, "settings", **{"pass": "specialize"})
    shell = component(specialize, "Microsoft-Windows-Shell-Setup")
    child(shell, "ComputerName", settings["vm"]["name"])
    child(shell, "TimeZone", "UTC")
    oobe = child(root, "settings", **{"pass": "oobeSystem"})
    intl = component(oobe, "Microsoft-Windows-International-Core")
    for key in ["InputLocale", "SystemLocale", "UILanguage", "UserLocale"]:
        child(intl, key, "en-US")
    shell = component(oobe, "Microsoft-Windows-Shell-Setup")
    options = child(shell, "OOBE")
    for key in ["HideEULAPage", "HideOnlineAccountScreens", "HideWirelessSetupInOOBE"]:
        child(options, key, "true")
    child(options, "ProtectYourPC", 3)
    account = child(child(child(shell, "UserAccounts"), "LocalAccounts"), "LocalAccount", **{f"{{{WCM}}}action": "add"})
    child(account, "Name", settings["vm"]["username"])
    child(account, "DisplayName", settings["vm"]["username"])
    child(account, "Group", "Administrators")
    password = child(account, "Password")
    child(password, "Value", settings["password"])
    child(password, "PlainText", "true")
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def run(argv):
    return subprocess.run(argv, check=True, capture_output=True, text=True)  # noqa: S603 -- Fixed media-building argv, no shell.


def build(settings, directory, scripts, plan=False):
    validate(settings)
    if not directory.is_absolute():
        raise ValueError("Use an absolute private media directory")
    protect(directory, True)
    for filename in ["install.iso", "manifest.json"]:
        protect(directory / filename)
    for kind in ["windows", "virtio"]:
        source = Path(settings["media"][kind + "_iso"])
        if source.is_symlink() or not source.is_file() or digest(source) != settings["media"][kind + "_sha256"]:
            raise ValueError(f"Missing or checksum-mismatched {kind} ISO")
    xml = answer_file(settings)
    # Keep only a combined hash in the protected manifest; credentials never appear in stdout or argv.
    identity = hashlib.sha256(
        xml
        + json.dumps(settings["vm"], sort_keys=True).encode()
        + Path(__file__).read_bytes()
        + (scripts / "Bootstrap.ps1").read_bytes()
        + (scripts / "SetupComplete.cmd").read_bytes()
        + json.dumps(settings["media"], sort_keys=True).encode()
    ).hexdigest()
    manifest_path = directory / "manifest.json"
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text())
        if manifest["identity"] != identity or digest(directory / "install.iso") != manifest["iso_sha256"]:
            raise ValueError("Prepared media changed; use a new private output directory and a new VM allocation")
        return {"changed": False, "manifest": manifest}
    if plan:
        return {"changed": True, "prepared": False}
    if (directory / "install.iso").exists():
        raise ValueError("Incomplete media build; inspect and remove the unrecorded ISO before retrying")
    sevenzip = "7z" if shutil.which("7z") else "7zz"
    if not shutil.which("xorriso") or not shutil.which(sevenzip):
        raise ValueError("Install xorriso and 7z/7zz on the controller before preparing Windows media")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="build-", dir=directory) as temporary:
        work = Path(temporary)
        tree = work / "iso"
        # Microsoft media can be UDF-only, which xorriso cannot extract.
        run([sevenzip, "x", "-y", "-o" + str(tree), settings["media"]["windows_iso"]])
        # ISO files are read-only; permit additions inside this private temporary copy.
        for path in [tree, *tree.rglob("*")]:
            if path.is_symlink():
                raise ValueError("Unexpected symlink in installation media")
            path.chmod(0o700 if path.is_dir() else 0o600)
        boot = tree / "efi/microsoft/boot/efisys_noprompt.bin"
        if not boot.is_file() or not (tree / "sources/boot.wim").is_file():
            raise ValueError("Require x64 Microsoft installation media with efisys_noprompt.bin")
        (tree / "Autounattend.xml").write_bytes(xml)
        # EI.cfg avoids an edition/product-key prompt; activation remains separate.
        (tree / "sources/ei.cfg").write_text("[EditionID]\nProfessional\n[Channel]\nRetail\n[VL]\n0\n")
        target = tree / "sources/$OEM$/$$/Setup/Scripts"
        target.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(scripts / "Bootstrap.ps1", target / "Bootstrap.ps1")
        (target / "SetupComplete.cmd").write_bytes(
            (scripts / "SetupComplete.cmd").read_text().replace("\n", "\r\n").encode("ascii")
        )
        (target / "allocation.json").write_text(json.dumps(settings["vm"]))
        for source, destination in [
            ("NetKVM/w11/amd64", "Drivers/NetKVM"),
            ("vioserial/w11/amd64", "Drivers/vioserial"),
            ("guest-agent/qemu-ga-x86_64.msi", "qemu-ga-x86_64.msi"),
        ]:
            output = target / destination
            output.parent.mkdir(parents=True, exist_ok=True)
            run(
                [
                    "xorriso",
                    "-osirrox",
                    "on",
                    "-indev",
                    settings["media"]["virtio_iso"],
                    "-extract",
                    "/" + source,
                    str(output),
                ]
            )
        output = work / "install.iso"
        run(
            [
                "xorriso",
                "-as",
                "mkisofs",
                "-iso-level",
                "3",
                "-J",
                "-joliet-long",
                "-r",
                "-V",
                "WIN11_AUTO",
                "-e",
                "efi/microsoft/boot/efisys_noprompt.bin",
                "-no-emul-boot",
                "-o",
                str(output),
                str(tree),
            ]
        )
        output.chmod(0o600)
        manifest = {"version": 1, "identity": identity, "allocation": settings["vm"], "iso_sha256": digest(output)}
        output.replace(directory / "install.iso")
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
        manifest_path.chmod(0o600)
    return {"changed": True, "manifest": manifest}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=["plan", "apply"])
    parser.add_argument("directory", type=Path)
    parser.add_argument("scripts", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    print(json.dumps(build(json.load(sys.stdin), args.directory, args.scripts, args.operation == "plan")))


if __name__ == "__main__":
    main()
