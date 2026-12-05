# Home infrastructure

The networks, compute resources, and hosted services that support the household and its development and administration activities.

## Language

### Networks

**Home network**:
The network for household devices and everyday household connectivity.
_Avoid_: Home infrastructure when referring specifically to the household network.

**Development network**:
The network for development and experimental systems, regardless of their operating system. Its short name is DEV.
_Avoid_: Lab as a synonym for this specific network.

**Infrastructure management network**:
The network for administering running infrastructure systems and network devices, including the **Proxmox host**, switches, and firewalls. Its short name is MGMT.
_Avoid_: Unqualified management network.

**BMC network**:
The network for dedicated server hardware controllers, called baseboard management controllers (BMCs), such as iDRAC. These controllers provide power control, remote console access, and virtual installation media independently of the server's operating system.
_Avoid_: Unqualified management network, infrastructure management network when referring to server hardware controllers.

### Compute

**Physical server**:
The hardware, including its processors, memory, disks, and network interfaces.
_Avoid_: Unqualified server or host when the distinction from virtual machines matters.

**Proxmox host**:
The system running Proxmox and hosting **Virtual machines**.
_Avoid_: Unqualified server or host when the affected system is ambiguous.

**Virtual machine**:
A computer provided by the virtualization platform on a **Proxmox host**. Its short name is VM.
_Avoid_: Unqualified server or host when the distinction from the **Physical server** or **Proxmox host** matters.

**Guest operating system**:
The operating system installed inside a **Virtual machine**.
_Avoid_: Guest when it is unclear whether it means the virtual machine or its operating system.

**Installation seed**:
The initial configuration and generated identities retained for a particular machine installation. Ordinary configuration changes preserve that installation's seed.
_Avoid_: Disposable cache when referring to an installation seed.

### Administration and controllers

**Administration workstation**:
The computer an administrator uses to operate the home infrastructure. It may host the **Automation controller** and provide access to the **UniFi controller**.
_Avoid_: Administration laptop when the computer's physical form is irrelevant, controller when referring to the administrator's computer.

**Automation controller**:
The execution environment from which infrastructure automation runs. It may reside on an **Administration workstation** or another computer.
_Avoid_: Unqualified controller, administration workstation when referring specifically to the automation environment.

**UniFi controller**:
The application used to manage UniFi network devices and wireless networks in the home infrastructure.
_Avoid_: Unqualified controller, UniFi VM when referring to the application rather than the computer hosting it.

### Ownership and recovery

**Automation-owned resource**:
A resource explicitly assigned to this automation to manage. A matching name or configuration alone does not establish ownership.
_Avoid_: Owned resource without identifying the owner.

**Ownership record**:
Persisted evidence identifying resources assigned to this automation. It can describe pending work and does not itself prove successful completion.
_Avoid_: Configuration backup, desired configuration as a synonym for ownership evidence.

**Configuration backup**:
A saved configuration intended to support recovery. It does not imply a full disk backup or a proven restore.
_Avoid_: State snapshot, unqualified snapshot when referring to a configuration backup.

**State snapshot**:
A record of observed state captured for inspection, rather than restoration.
_Avoid_: Configuration backup, recovery backup.

**Manual DHCP standby**:
A replacement DHCP service kept inactive during normal operation and activated deliberately by an operator.
_Avoid_: Automatic failover, powered-off device when referring to the inactive DHCP service.
