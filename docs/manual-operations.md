# Manual operations

Use these instructions for trust enrollment, physical installation, native-client checks and recovery. Playbooks and role contracts define automated operations and their inputs.

## Enroll trust and credentials

Obtain SSH public host keys through a trusted console or an already verified session. For a Linux host, read `/etc/ssh/ssh_host_ed25519_key.pub` and inspect its fingerprint with `ssh-keygen -lf`. For a switch already trusted on the administration workstation, use `ssh-keygen -F <address> -f ~/.ssh/known_hosts`.

Store the complete key type and base64 public key as `ssh_host_public_key` in private inventory. A network scan provides a candidate, not verified identity. Include additional `ssh_trust_names` only after confirming they identify the same device. Run [trust preparation](../playbooks/prepare-ssh-trust.yml), then verify authenticated access. Run independent playbook processes sharing controller trust files sequentially.

For TLS, compare a candidate certificate's SHA-256 fingerprint through an independently trusted device session. Verify its hostname and validity before trusting it or sending credentials. Resolve certificate mismatches by correcting trust or naming; retain certificate validation.

Use the native `ansible-vault` editor for device credentials. Keep a protected recovery copy of the encrypted store and its unlock password separately. Keep editor swap, backup and history files from retaining plaintext secrets. Unlocking the store and authenticating to a device are separate checks; changing the store does not change a device's password.

## Observe physical installation targets

Before preparing unattended Proxmox media, boot an original installer into its full debug shell using the server console. Stop before starting installation and inspect:

```bash
lsblk -d -b -o NAME,TYPE,SIZE,MODEL,SERIAL,WWN,LOG-SEC
ls -l /dev/disk/by-id/
ip -br link
udevadm info --query=property --name=/dev/<observed-device>
```

Use the logical RAID disk's observed `ID_SERIAL`, rather than a physical member's or controller's identity. Match the management NIC's permanent MAC to its cabling. Verify both installer filters in that environment before booting prepared media, which can immediately format its selected disk. iDRAC inventory alone cannot establish Linux udev identifiers.

For [native Mac ISO hosting](../roles/idrac_iso/tasks/mount.yml), use the logged-in desktop session and connect Ethernet to the BMC recovery path. Use the declared static address, disable competing Wi-Fi/VPN/bridging, and allow the native Python server through the Mac firewall. iDRAC must reach the Mac's HTTP service. Keep the Mac powered, awake and connected until installation finishes reading the media.

Shut down a discovery environment before changing its media. Eject the mounted image using its original inputs, then mount the replacement. Mount/read-back success establishes media state; confirm boot and installation through the console.

## Enroll the UniFi controller

1. From the administration workstation, open the inventory-declared controller endpoint over the administration tunnel. Compare the initial certificate fingerprint with the result of [host verification](../playbooks/verify-unifi-host.yml), obtained through pinned SSH, before entering credentials.
2. Complete local-only console setup with a unique password. Keep remote management and automatic application/device updates disabled. Leave adoption and restore for their separately reviewed operations.
3. Upload the prepared `gui-cert.pem` and `gui-key.pem` from the same checkout's UniFi installation seed through the console's certificate settings. Keep the private key protected and trust only the reviewed certificate on the workstation.
4. Run [configuration readiness verification](../playbooks/verify-unifi-config-ready.yml). Resolve certificate, DNS and isolation failures before continuing.
5. Create a local Network Integrations API key with the narrowest available scope supporting the required reads and network/WLAN writes. If the installed release lacks a narrower scope, treat it as a controller credential and rotate or revoke it deliberately.
6. Add the key and household WLAN credentials to the existing device entry in Vault. Use the fields referenced by [the site role](../roles/unifi_site/tasks/_run.yml), preserving other entries. Keep credentials out of command arguments and shared output.

## Verify from the native client

After preparing or changing administration routes, refresh the WireGuard client configuration with [client preparation](../playbooks/prepare-wireguard-client.yml) and re-import it into the native Mac app. Preserve the original encrypted key store when moving checkouts; generating another identity is not recovery.

Test from native macOS Terminal on the intended HOME connection, with other VPNs disabled:

1. With the administration tunnel off, confirm that management and enabled DEV/BMC destinations are inaccessible.
2. Enable the tunnel. Inspect routes with `route -n get <address>` and test the intended SSH, HTTPS and DNS services. Confirm iDRAC HTTPS works while unapproved iDRAC SSH and DEV-gateway GUI access remain blocked. General internet traffic should continue through HOME.
3. Disable the tunnel and confirm those protected destinations are blocked again. Repeat on each supported wired or Wi-Fi access path.

Container ICMP results and a WireGuard handshake alone cannot establish native-client access or isolation. After DHCP changes, verify an actual client lease or renewal, gateway/DNS options and connectivity; saved configuration and isolated packet tests do not establish household operation.

## Recover an interrupted operation

Preserve installation seeds and ownership records, including those under `.cache`. Some media contain generated private identities and cannot be rebuilt as disposable downloads. An ownership record can describe pending work; inspect the recorded phase and actual resource before resuming.

For a timed-out iDRAC configuration or media POST, inspect the saved submission record and recovered endpoint before retrying. The device can accept the request before its response is lost. Use the recorded task path for status and completion checks. If a task is waiting for a host reboot, inspect it and plan that reboot before submitting another import.

When an iDRAC address changes, distinguish its current reachable endpoint from its desired address. Establish the new address through direct BMC access before updating `idrac_controller_endpoint`, and deliberately reconcile an old hosts entry. Preserve the verified certificate identity. If both endpoints are unreachable, use the physical console and retained records.

Before rebooting the Proxmox host, retain direct same-subnet management or console access while its firewall VM and gateway are down. Verify services after boot; configured startup delays do not establish application readiness.

If a [Proxmox bridge apply](../roles/proxmox_host/tasks/_bridges.yml) loses SSH, inspect the reload error from the console. For a first creation, remove `/etc/network/interfaces.d/ansible-guest-bridges` and run `ifreload --all`. For a replacement, restore the previous snippet from the reported `/root/ansible-network-*` recovery directory before reloading. Restore the saved main `interfaces` file only if it changed. Reverting bridges interrupts attached guests.

For switch network recovery, compare running and startup state with the captured baseline before saving. Before restoring IPv4 routing, remove any newly added SVI that would unintentionally route between VLANs. Confirm management access and household service before saving the reviewed state.

For an interrupted Windows installation, inspect the console, disk and recorded phase. A running installation can resume through the same create command. Start a stopped installation explicitly through Proxmox before rerunning create; reconcile partial allocation against `intent.json`. Retain the record when removing an ejected remote installation ISO. Local preparation still requires the recorded local ISO to match its manifest.

## Check recovery coverage

A configuration backup is not proof of restoration. Keep recovery credentials separately; Vault encryption does not automatically encrypt exported backups.

- iDRAC Default SCP exports leave some settings commented out. Review them before import and retain the separately saved Enterprise license XML.
- Cisco running/startup text can differ because a certificate is represented inline in one and by an NVRAM reference in the other. Those exports omit the separate VLAN database, IOS images and separately stored certificates/private keys.
- FortiGate exports do not cover firmware, logs or separate recovery credentials. Confirm certificate/private-key recoverability for the actual device before relying on the export.
