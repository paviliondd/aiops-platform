# Install AIOps on a Kubernetes cluster

`install.sh` installs AIOps on **the cluster your kubectl points to**. It recognises the distribution, storage, Ingress and Prometheus, and picks how to get the images there. No separate Keycloak, Redis or database is needed.

You need `kubectl` with permission to create a namespace and a ClusterRole. For clusters on your own machine you also need Docker, to build the images. Helm is downloaded and checksum-verified if it is missing.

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
| `./install.sh install --yes` | Installs or upgrades. Passwords and data are kept |
| `./install.sh info` | Shows the address, the account and the password again |
| `./install.sh password --reset` | Sets a new random administrator password |
| `./install.sh expose` | Changes the way in: own domain, load balancer, new secret address (`--new-entry`), or nothing public (`--local-only`) |
| `./install.sh open` | Opens the interface on this machine only, through `kubectl` |
| `./install.sh ai` | Connects an AI provider |
| `./install.sh notify` | Sends alerts to Telegram, Slack or Teams |
| `./install.sh fixes on` | Allows approved changes to run. Off by default |
| `./install.sh doctor` | Finds common problems and explains the fix |
| `./install.sh backup` | Backs up the database now |
| `./install.sh uninstall` | Removes AIOps and keeps the data. `--delete-data` removes that too |

## Signing in

At the end the script prints an HTTPS address with a random secret part, the `admin` account and a random 20-character password. Without the secret part a visitor only gets a 404, even for the sign-in page. The port is random between 30000 and 32767 and stays the same after upgrades; choose it with `--node-port`.

The browser warns the first time because your machine made the certificate; compare the printed fingerprint, or use your own domain with `./install.sh expose --host aiops.example.com --tls-secret aiops-tls`. If the page does not open, allow that TCP port in the firewall of your cloud provider and of the machine. Managed clouds (EKS, GKE, AKS and similar) publish nothing by themselves: use `--load-balancer` or a domain. To find the public IP the script asks `checkip.amazonaws.com` or `api.ipify.org`; an address given with `--panel-address` is used first.

Ports 3000 and 8080 belong to the Docker Compose demo only.

## Storage, images and permissions

A new kubeadm cluster has no storage. The script then offers to install [local-path](https://github.com/rancher/local-path-provisioner), which keeps the data on one node's disk: if that disk fails, the data is lost, so copy backups elsewhere. Without questions:

```bash
./install.sh install --yes --install-storage
```

For a remote cluster without access to the published images, use your own registry:

```bash
./install.sh install --registry registry.example.com/aiops --push
```

AIOps reads pods, logs, events, workloads, nodes, volumes, quotas and jobs, and never reads Secrets. Node figures come from each kubelet (port 10250) through an account of its own that may only read `nodes/stats` and cannot run commands. It cannot change anything until you run `fixes on`; after that each change still needs an approval by a second person, and two people when the environment is `production`. Use `--watch shop,api` to limit it to some namespaces.

Sources outside the cluster are declared in JSON files: logs with `--log-sources`, traces from Tempo or Jaeger with `--trace-sources`, AWS accounts (read only) with `--aws`. The fields are listed in [LOG-SOURCES](LOG-SOURCES.md), [TRACES](TRACES.md) and [AWS](AWS.md). The page **Data coverage** shows what AIOps cannot read and the smallest permission that would change it.

To see it work on a real failure in its own namespace:

```bash
scripts/demo-incident.sh --lang en
```

A Linux machine without Kubernetes needs 2 GB of memory (4 GB is better), 6 GB of free disk, systemd or OpenRC, and root or sudo. `./install.sh install --install-cluster` then installs a pinned, checksum-verified k3s first; `k3s-uninstall.sh` removes it with everything in it. On macOS and Windows, turn on Kubernetes in Docker Desktop (on Windows, run the commands inside WSL 2). Every machine needs `curl` and internet access to GitHub, ghcr.io and Docker Hub; amd64 and arm64 are supported.

Every change is installed for real on empty Ubuntu 22.04 and 24.04 machines (amd64 and arm64) with k3s, on kind without storage, and with Docker Compose. Every release, and every week, the public images are installed on machines without Docker. Other distributions are recognised by tested rules but have not been installed on yet. The interface has a VI/EN switch in the top bar; the other guides are in Vietnamese.
