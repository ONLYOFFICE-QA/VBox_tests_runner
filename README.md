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

One command runs two kinds of desktop tests:

- by default, the Dep.Tests/puppeteer tests (`run.py --host native`) on the
  portable build, which run.py downloads on each VM, or with `--package` on
  the installed Community or Enterprise package;
- with `--old`, the desktop_editor_testing tests.

### desktop_tests_config.json Parameters

Both kinds of tests:

- **title**:
  Name in the report file names and messages.
- **token_file** _(optional)_:
  File name containing the Telegram token,
  located in the `~/.telegram` directory (default: `token`).
- **chat_id_file** _(optional)_:
  File name containing the Telegram chat ID,
  located in the `~/.telegram` directory (default: `chat`).
- **report_chat_id_file** _(optional)_:
  File name of one more chat for the report, in `~/.telegram`.
- **password** _(optional)_:
  Password for the virtual machine user, when the VM folder has no
  `password` file.
- **report_portal.project_name**:
  Report Portal project of `--connect-portal`.
- **hosts** _(required)_:
  List of virtual machine names to run tests on.
- **hosts_arm64** _(optional)_:
  The list used instead of `hosts` on an arm64 host.
- **packages** _(required for puppeteer `--package` and for `--old`
  `community`, `enterprise` without `--update-from-version`)_:
  `packages.<package>.app_dir.linux` and `.windows`: folder of the installed
  app on the VM for `community` and `enterprise`, passed to run.py as
  `nativeOptions.appDir`; the `--old` VM script checks the installed build
  there.

Only `--old`:

- **desktop_script**:
  Repository of desktop_editor_testing.
- **branch** _(optional)_:
  Its branch (default: `master`).

Only the puppeteer tests:

- **dep_test_repo**, **dep_test_branch**:
  Dep.Tests repository and branch (default: its default branch).
- **pp_files_repo**, **pp_files_branch**:
  Repository of the test files and its branch.
- **document_formats_repo**, **document_formats_branch**:
  Repository of the format registry and its branch.
- **suite** _(optional)_:
  Suite of `test-suites/native/` (default: `daily`).
- **run_options** _(optional)_:
  Extra `run.py` options, e.g. `["--rerun-failed"]`.
- **config_params** _(optional)_:
  Extra `run.py --config_params` values, e.g. `["testOptions.lang=en-US"]`.

### Desktop Test Commands

```bash
uv run inv desktop-test -v 10.0.5.63
uv run inv desktop-test --old -v 10.0.5.63
```

`desktop-pp-test` is an alias of `desktop-test`.

### Desktop-test Flags

| Flag | Short | Tests | What it does |
| --- | --- | --- | --- |
| `--version` | `-v` | both | Build, e.g. `10.0.5.63` (required) |
| `--name` | `-n` | both | One VM or a list like `"['Windows10','Ubuntu22']"` |
| `--processes` | `-p` | both | VMs at once (default: `1`) |
| `--telegram` | `-t` | both | Report to Telegram; `--old`: not with `--name` |
| `--headless` | `-h` | both | Linux VMs without a VirtualBox window |
| `--package` | `-a` | both | Package to test, see below |
| `--suite` | `-s` | puppeteer | Suite instead of the one of the config |
| `--test-path` | `-e` | puppeteer | Path in `puppeteer/tests`, not a suite |
| `--only-report` | `-o` | puppeteer | Only merge the VM reports and send them |
| `--restore-snapshot-after` | `-f` | both | Restore the snapshot after tests |
| `--old` | `-l` | old | Run the desktop_editor_testing tests |
| `--detailed-telegram` | `-d` | old | Send screenshots to Telegram |
| `--connect-portal` | `-c` | old | Send the report to the portal |
| `--only-portal` | `-y` | old | Only send the existing report to the portal |
| `--update-from-version` | `-u` | old | Version to update from |
| `--custom-config` | `-m` | old | Use and upload `custom_config.json` |
| `--retest` | `-r` | old | Run again the VMs with errors in the report |
| `--open-retries` | | old | Retries of opening the app |

A flag of the other kind of tests stops the command.

`--package` values:

- puppeteer: `community`, `enterprise`; without `--package`, the portable
  build. Reports go to `<version>_<package>`.
  - The host downloads each installer (deb, rpm, exe of the package checker
    templates) once into `tmp/packages/<version>` and uploads it to the VMs
    that need it. The VM package comes from the VirtualBox OS type, as in
    `--old`; an OS with no package gets a `PACKAGE_NOT_EXISTS` row.
  - On the VM the script installs it before run.py: `dpkg -i` or
    `rpm -Uvh`, strict about dependencies; on Windows the setup with
    `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART` and its log in `out/install.log`.
    It then checks that the tested build is installed in `app_dir`.
    A failed step skips run.py and its error is the last line of
    `out/vm_run.log` and of the report row.
- `--old`: `community` (default), `enterprise`, `snap`, `appimage`, `flatpak`.
  Reports go to `<version>_<package>`, Community to `<version>`.
  Enterprise packages exist only as deb, rpm and exe.
  - `community`, `enterprise`: the host downloads the installer as for the
    puppeteer tests and the VM script installs it with the same commands
    before `invoke open-test`, with its output in `install.log` of the VM
    report folder.
  - `appimage`: the host downloads the AppImage of the build and of the VM
    architecture from the artifacts of the `Build APPIMAGE package` workflow
    of ONLYOFFICE/appimage-desktopeditors with `~/.github/token` (artifacts
    are kept 28 days) into `tmp/packages/<version>`. The VM script makes it
    executable and passes it as `--package-path`.
  - `snap`, `flatpak` and `--update-from-version`: desktop_editor_testing
    downloads and installs the package on the VM (`--install`).
    `--update-from-version` works only with `community` and `enterprise`.
  - A package the host could not download gets a `CANT_GET_PACKAGE` row and
    an OS with no package a `PACKAGE_NOT_EXISTS` row; the VM does not start.
    A failed install gets a `NOT_INSTALLED` row with no retry.

The scheduler runs `desktop_pp_community` and `desktop_pp_enterprise` after
`core` (`scheduler_config.json`). A running scheduler reads this file again before
every check, no restart is needed.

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
