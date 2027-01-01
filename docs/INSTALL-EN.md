# Install on a Kubernetes cluster

`install.sh` installs AIOps on **the cluster your kubectl points to**. It recognises the distribution, storage, Ingress and Prometheus, and chooses how the images reach the cluster. You do not need to prepare a database or a sign-in system.

The interface is available in English and Vietnamese; switch with **VI/EN** at the bottom of the menu. The other guides are in Vietnamese.

## Requirements

| Machine | What you need first | Command |
|---|---|---|
| You already have Kubernetes 1.26 or newer | `kubectl` connected to it, allowed to create a namespace and a ClusterRole | `./install.sh --lang en` |
| Linux without Kubernetes | 2 GB of memory (4 GB is better), 6 GB of free disk, systemd or OpenRC, root or sudo | `./install.sh install --install-cluster --lang en` |
| macOS or Windows | Docker Desktop with **Settings > Kubernetes** turned on. On Windows, run the commands inside WSL 2 | `./install.sh --lang en` |

- amd64 and arm64 are supported.
- `curl` and internet access to GitHub, ghcr.io and Docker Hub are required.
- Helm is downloaded and checksum-verified if it is missing.
- With `--install-cluster` the script installs a pinned, checksum-verified [k3s](https://k3s.io). `k3s-uninstall.sh` removes it with everything in it.

## Install

```bash
git clone https://github.com/paviliondd/aiops-platform.git && cd aiops-platform
```

```bash
./install.sh --lang en
```

Without a command the script opens a menu. The same actions are available directly:

| Command | What it does |
|---|---|
| `./install.sh detect` | Shows the cluster and the choices; changes nothing |
| `./install.sh install --dry-run` | Shows what would be installed. `expose`, `fixes`, `terraform` and `uninstall` accept `--dry-run` too; every other command refuses it |
| `./install.sh install --yes` | Installs or upgrades. Passwords, data and earlier options are kept |
| `./install.sh status`, `doctor` | Shows the state; finds common problems and explains the fix |
| `./install.sh info` | Shows the address, the account and the password again |
| `./install.sh password --reset` | Sets a new random administrator password |
| `./install.sh expose` | Changes the way in |
| `./install.sh open` | Opens the interface on this machine only, through `kubectl` |
| `./install.sh ai` | Connects an AI provider |
| `./install.sh notify` | Adds an alert channel: Telegram, email, Slack, Teams, Lark, Discord, Viber, PagerDuty, incident.io, ServiceNow, phone calls or a webhook |
| `./install.sh webhook` | Shows the address and key other systems use to send alerts in |
| `./install.sh fixes on` | Allows approved changes to run. Off by default |
| `./install.sh terraform on` | Lets approved Terraform plans create resources in your AWS account. Off by default |
| `./install.sh backup`, `restore` | Backs up and restores the database |
| `./install.sh uninstall` | Removes AIOps and keeps the data, the password and the address. `--delete-data` removes that too |

## Signing in

At the end the script prints an HTTPS address with a random secret part, the `admin` account and a random 20-character password. Without the secret part a visitor only gets a 404, even for the sign-in page.

- The port is random between 30000 and 32767 and stays the same after upgrades. Choose it with `--node-port`.
- The browser warns the first time because the certificate was made on your machine. Compare the printed fingerprint, or use your own domain: `./install.sh expose --host aiops.example.com --tls-secret aiops-tls`.
- If the page does not open, allow that TCP port in the firewall of your cloud provider and of the machine.
- Managed clouds (EKS, GKE, AKS and similar) publish nothing by themselves. Use `--load-balancer` or a domain.
- To find the public IP the script asks `checkip.amazonaws.com` or `api.ipify.org`. An address given with `--panel-address` is used first.

## After installing

1. Open **Detect → Data coverage** after about a minute. It shows what AIOps cannot read and the smallest permission that would change it.
2. Connect AI if you want deeper analysis. Common failures are diagnosed without it.
3. Add an alert channel. Without one, incidents appear in the interface only.
4. Create accounts for your team in **Settings → Accounts & teams**. The person who requests a change cannot approve it.
5. See it work on a real failure, in a namespace of its own that is removed afterwards:

    ```bash
    scripts/demo-incident.sh --lang en
    ```

## Permissions

AIOps reads pods, logs, events, workloads, nodes, volumes, quotas and jobs. It never reads Secrets. Node figures come from each kubelet (port 10250) through an account of its own that may only read `nodes/stats` and cannot run commands.

It cannot change anything until you run `fixes on`. After that each change still needs approval by a second person, and by two people when the environment is `production`. Use `--watch shop,api` to limit AIOps to some namespaces.

## Storage

A new kubeadm cluster has no storage. The script then offers to install [local-path](https://github.com/rancher/local-path-provisioner), which keeps the data on one node's disk. If that disk fails the data is lost, so copy backups elsewhere. Without questions:

```bash
./install.sh install --yes --install-storage
```

## Private registry

For a cluster that cannot pull the published images:

```bash
./install.sh install --registry registry.example.com/aiops --push
```

## Backup, restore and upgrade

AIOps backs up its database every night and keeps 14 copies inside the cluster. Copy one to your machine; the file is read back to the end to prove that it works:

```bash
./install.sh backup --to aiops-backup.dump
```

Restore a copy from the cluster, or from a file. This **replaces all current data**; the present data is first kept as `before-restore-….dump`:

```bash
./install.sh restore --from aiops-backup.dump
```

Upgrade after taking a backup:

```bash
git pull && ./install.sh install --yes
```

## More data

Sources outside the cluster are declared in JSON files: logs with `--log-sources` ([fields](LOG-SOURCES.md)), traces from Tempo or Jaeger with `--trace-sources` ([fields](TRACES.md)), and AWS accounts, read only, with `--aws` ([fields](AWS.md)). What has been tested, and how far, is on the [support page](COMPATIBILITY.md).
