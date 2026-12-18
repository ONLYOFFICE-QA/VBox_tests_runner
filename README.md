# VBox Tests Runner

## 📚 Table of Contents

- [Description](#description)
- [Requirements](#requirements)
- [Installing](#installing)
- [VM Configuration](#vm-configuration)
- [Desktop Tests](#desktop-tests)
  - [desktop_tests_config.json Parameters](#desktop_tests_configjson-parameters)
  - [Desktop Test Commands](#desktop-test-commands)
  - [Desktop-test Flags](#desktop-test-flags)
  - [Restoring the Test VMs](#restoring-the-test-vms)
- [Builder Tests](#builder-tests)
  - [builder_tests_config.json Parameters](#builder_tests_configjson-parameters)
  - [Builder Test Commands](#builder-test-commands)
  - [Builder-test Flags](#builder-test-flags)
- [Sending Messages to Telegram](#sending-messages-to-telegram)
- [Report Portal Connection](#report-portal-connection)
- [Downloading Virtual Machines](#downloading-virtual-machines)
- [Package URL Checker](#package-url-checker)
- [Logs](#logs)

---

## Description

A project for running tests inside VirtualBox virtual machines.

## Requirements

- Python 3.13
- VirtualBox 7.2.22
- [Python package manager: uv](https://docs.astral.sh/uv/)

## Installing

1. Install the `uv` package manager:

   ```bash
   pip install uv
   ```

2. [Downloading](#downloading-virtual-machines)
   or create VirtualBox virtual machines for testing.
3. Set up [VM Configuration](#vm-configuration):

   - Make sure to specify the name of your network adapter.

4. _(Optional)_ Set up
   [Sending Messages to Telegram](#sending-messages-to-telegram)
5. _(Optional)_ Set up
   [Report Portal Connection](#report-portal-connection)

---

## VM Configuration

### Configure the file `./vm_configs/vm_config.json`

#### Base Specifications

- **cpus** _(optional)_:
  Number of virtual CPUs allocated to the VM.
- **memory** _(optional)_:
  Amount of RAM in megabytes.
- **audio** _(optional)_:
  Set to `false` to disable audio devices and reduce overhead.
- **nested_virtualization** _(optional)_:
  Enables nested virtualization, allowing the VM to run other virtual machines.
- **speculative_execution_control** _(optional)_:
  Enables protection against speculative execution
  vulnerabilities (e.g., Spectre, Meltdown).

#### Network Configuration

`network` is a list of the VM's network adapters:

- **adapter_number** _(optional)_:
  Number of the VM's network adapter, from 1 (default: `1`).
- **connect_type** _(required)_:
  Network connection type: `bridged`, `nat`, `hostonly` or `intnet`.
- **adapter_name** _(optional)_:
  Name of the host interface the adapter is attached to.
  If it is empty, a `bridged` adapter keeps the VM's interface when it is up
  (otherwise the first wired interface that is up), and a `hostonly`
  adapter keeps the VM's host-only interface when it is up
  (otherwise the first host-only interface that is up).

`default` holds the settings of every VM, `vm_specific` overrides them by VM name;
a VM's `network` replaces the default list as a whole.
By default a VM uses NAT on adapter 1 and host-only on adapter 2:
the host connects to it over SSH on its host-only address (`192.168.56.x`),
which the DHCP of VirtualBox gives out, and the VM goes to the internet
through NAT. With a bridged adapter, a VM could get a LAN address
the host can't reach. The host needs a host-only interface with its
DHCP server enabled (VirtualBox: File > Tools > Network Manager).
Exceptions in `vm_specific`: Windows VMs use NAT only (they are reached
through the Guest Additions); the arm64 VMs of the macOS host and `KUbuntu`
stay bridged. `AlmaLinux9.9`, `CentOs9`, `Debian12` and `Debian13` stay
bridged too, because their snapshots don't bring up both adapters by DHCP
(the first three don't configure the second adapter,
Debian12 leaves the NAT adapter without an address).
`Ubuntu16` stays bridged as well.

---

## Desktop Tests

### desktop_tests_config.json Parameters

- **branch** _(optional)_:
  Git branch to download the script from (default: `master`).
- **token_file** _(optional)_:
  File name containing the Telegram token,
  located in the `~/.telegram` directory (default: `token`).
- **chat_id_file** _(optional)_:
  File name containing the Telegram chat ID,
  located in the `~/.telegram` directory (default: `chat`).
- **password** _(optional)_:
  Password for the virtual machine user.
- **hosts** _(required)_:
  List of virtual machine names to run tests on.

### Desktop Test Commands

```bash
uv run inv desktop-test
```

### Desktop-test Flags

- `--version` or `-v` _(required)_:
  Specifies the version of DesktopEditor.
- `--headless` or `-h` _(optional)_:
  Runs virtual machines in the background (headless mode).
- `--processes` or `-p` _(optional)_:
  Number of threads to run tests in multithreaded mode (default: `1`).
- `--name` or `-n` _(optional)_:
  Name of a specific virtual machine to selectively run tests.
- `--connect-portal` or `-c` _(optional)_:
  Enables report upload to Report Portal.
- `--telegram` or `-t` _(optional)_:
  Send the report to Telegram.
- `--restore-snapshot-after` _(optional)_:
  Restore the VM snapshot after the tests too, as before them: the state the run
  left and its disk image on the host are dropped. Also for `desktop-pp-test` (`-r`).
- `--enterprise` _(optional)_:
  Test the Enterprise packages (deb, rpm and exe) instead of the Community
  ones; not together with `--snap`, `--appimage` or `--flatpak`. Reports go to
  `<version>_enterprise`. The VMs run the `--enterprise` option of
  desktop_editor_testing (in its master since PR 62).

### Restoring the Test VMs

Rolls the VMs of a VirtualBox group (by default `DesktopTests`, the test VMs)
back to their current snapshot, the same rollback the tests do before a run.
A running VM and a VM without a snapshot are skipped.

```bash
uv run inv reset-last-snapshot
```

- `--group-name` or `-g` _(optional)_:
  VirtualBox group name (default: `DesktopTests`).
  `-g None` restores all VMs of VirtualBox, the ones outside the group too
  (asks before it):

  ```bash
  uv run inv reset-last-snapshot -g None
  ```

- `--names` or `-n` _(optional)_:
  Only these VMs of the group: a name `-n Windows10`, a list `-n "['Windows10','Ubuntu22']"`,
  `-n Windows10,Ubuntu22` or `-n Windows10 -n Ubuntu22`.
- `--stop` or `-s` _(optional)_:
  Power off running VMs first, as the tests do (asks for confirmation, `n` by default).
- `--dry-run` or `-d` _(optional)_:
  Only show which snapshot each VM would be restored to.

---

## Builder Tests

### `builder_tests_config.json` Parameters

- **dep_test_branch** _(optional)_:
  Git branch from which the `dep_test`
  script will be downloaded (default: `master`).
- **build_tools_branch** _(optional)_:
  Git branch for downloading `build_tools` scripts (default: `master`).
- **office_js_api_branch** _(optional)_:
  Git branch for downloading `office_js_api` scripts.
  The branch is chosen in this order: the configured one if the repository
  has it; else the branch of the tested version (`hotfix/v10.0.5`, then
  `release/v10.0.5` for `10.0.5.x`; `develop` for `99.99.99.x`);
  else `master`.
- **document_builder_samples** _(optional)_:
  Git branch for downloading `document_builder_samples` (default: `master`).

Before cloning, each branch above is looked up in its repository
(`git ls-remote`). A branch the repository does not have is replaced
by the default branch (`master`; for `office_js_api_branch` first by
the branch of the tested version, see above). The replacement is written
to the report: `<version>_missing_branches.csv` in the version report
folder, merged into the full and the errors-only report as a
`Branch_check` row. The branch of every repository is printed as a table
before and after the tests, and the Telegram message lists it too,
marking branches found by version and replaced ones.

- **token_file** _(optional)_:
  File name containing the Telegram token,
  located in the `~/.telegram` folder (default: `token`).
- **chat_id_file** _(optional)_:
  File name containing the Telegram chat ID,
  located in the `~/.telegram` folder (default: `chat`).
- **password** _(optional)_:
  Password for the virtual machine user.
- **hosts** _(required)_:
  Array of virtual machine names to run the tests on.

### Builder Test Commands

```bash
uv run inv builder-test
```

### Builder-test Flags

- `--version` or `-v` _(required)_:
  Specifies the version of DocBuilder.
- `--headless` or `-h` _(optional)_:
  Runs virtual machines in the background (headless mode).
- `--processes` or `-p` _(optional)_:
  Amount threads to run tests in multithreaded mode (default: `1`).
- `--name` or `-n` _(optional)_:
  Name of the virtual machine to selectively run tests.
- `--connect-portal` or `-c` _(optional)_:
  Enables report upload to Report Portal.
- `--telegram` or `-t` _(optional)_:
  Send the report to Telegram.
- `--restore-snapshot-after` or `-r` _(optional)_:
  Restore the VM snapshot after the tests too, as before them: the state the run
  left and its disk image on the host are dropped.

---

## Sending Messages to Telegram

To enable Telegram notifications (e.g. script termination reports),
you need to create the following files in the `~/.telegram` directory:

- `token` — contains the Telegram bot token.
- `chat` — contains the Telegram chat ID (channel or user).

### Using a Proxy

To send messages via a proxy, create an additional file at
`~/.telegram/proxy.json` with the following content:

```json
{
  "login": "",
  "password": "",
  "ip": "",
  "port": ""
}
```

---

## Report Portal Connection

To enable integration with Report Portal,
you need to create a configuration file at the following path:
`~/.report_portal/config.json`

The file should have the following structure:

```json
{
  "endpoint": "https://reports.<your-host>.com",
  "api_key": "your_api_key"
}
```

## Downloading Virtual Machines

### S3 Authentication

By default, S3Wrapper will look for your
AWS credentials in the `~/.s3` directory:

- `~/.s3/key` - contains your AWS Access Key ID
- `~/.s3/private_key` - contains your AWS Secret Access Key

### Downloading Virtual Machines Usage

To automatically download virtual machine .zip
images from your configured S3 bucket, you can use the download-os task.

```bash
uv run inv download-os
```

### Download-os Flags

- `--cores` or `-c` _(optional)_ Amount threads to run
  tests in multithreaded mode.

### `s3_config.json` Parameters

- **bucket_name** _(required)_:
  The name of the S3 bucket that contains VM image archives (.zip files).
- **region** _(required)_:
  AWS region where the S3 bucket is located.
- **download_dir** _(optional)_:
  Local directory path where downloaded images should be saved.
  (default location: `Project_dir/downloads`)

## Package URL Checker

PackageURLChecker is a utility for validating the existence
of software package URLs (builder, desktop, etc.)
based on version.

### Package URL Checker Usage

Run the URL checker using:

```bash
uv run inv check-package --version 9.0.0.123
```

### Package URL Checker Flags

- `--version` or `-v` _(required)_:
  Specifies the version of pakages.

`--name` or `-n` _(optional)_:
Specifies a particular category to check (e.g. core, builder, desktop).

## Logs

The logs of the tests are in `reports/logs`:

- `<test>_<vm>_<time>.log`: everything the runner prints during the test of a VM,
  with the time and the level; warnings and errors with their traceback.
- `<vm>_<time>_guest.log`: the whole output of the test script on the VM (Windows
  VMs and the conversion tests; other Linux VMs have it in the log above).
- `<vm>_<time>_output.log`: the output of the conversion tests run on the host.

Old logs are deleted when a new one is created: at most the last 10 logs of each
kind are kept, for 14 days (`KEEP_LOGS` and `KEEP_DAYS` in `frameworks/logs.py`).
