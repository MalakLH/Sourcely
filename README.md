# Sourcely

<div align="center">
  <img src="services/ui_service/assets/Sourcely.png" alt="Sourcely Logo" width="400"/>

  **Local-First AI Developer Agent**

  Grounded documentation Q&A • Web and GitHub discovery • Isolated code execution • Security scanning
</div>

Sourcely is a local-first developer assistant built with LangGraph, FastAPI, Streamlit and Ollama. It combines documentation retrieval, external search, static security analysis and explicitly authorized code execution in a modular service architecture.

The platform supports two deployment modes: **Kubernetes (k3s + Helm + Argo CD)** for reproducible local infrastructure and GitOps, and **Docker Compose** for service development.

## Features

- **Docs Expert:** semantic retrieval from a persistent LanceDB corpus of Kubernetes, Python and Docker documentation, with source citations and confidence-aware web fallback.
- **Web Guide:** ranked results from SearXNG and the GitHub API.
- **Sandbox Studio:** isolated code execution using Docker containers or Kubernetes Jobs, depending on the deployment backend.
- **Code Scanner:** Bandit and Semgrep static analysis, with optional local LLM-generated explanations and remediation suggestions.
- **Execution audit:** a persistent SQLite hash-chained ledger with integrity verification.
- **Local inference:** Ollama runs on the host, so LLM inference does not require a hosted AI API.

Local-first does not mean fully offline: web search, GitHub requests and the initial download of dependencies, models and images require internet access.

## Architecture

```mermaid
flowchart TD
    User["Developer"] --> Ingress["Traefik ingress"]
    Ingress --> UI["Streamlit UI · 8501"]
    UI --> Agent["LangGraph Agent · 8000"]
    Agent --> Docs["Docs Service · 8002"]
    Agent --> Web["WebGuide Service · 8003"]
    Agent -->|"Explicit authorization"| Sandbox["Sandbox Service · 8001"]
    UI --> Scanner["Scanner Service · 8004"]
    Docs --> DB[("LanceDB")]
    Docs --> Cache[("Embedding model cache")]
    Web --> SearXNG["SearXNG · 8080"]
    Web --> GitHub["GitHub API"]
    SearXNG --> Internet["External search engines"]
    Agent --> Ollama["Host Ollama · 11434"]
    Scanner -.->|"Optional explanations"| Ollama
    Sandbox --> Ledger[("SQLite execution ledger")]
    Sandbox --> Jobs["Isolated Kubernetes Jobs"]
```

The diagram shows the Kubernetes deployment. In Compose mode, the browser connects directly to Streamlit and the sandbox uses hardened Docker containers instead of Kubernetes Jobs.

### Request flow

1. The user submits a question in Agent Workspace or explicitly requests an execution in Sandbox Studio.
2. LangGraph routes a question to the documentation or web tool, using the local LLM with deterministic fallback routing.
3. Documentation retrieval supplies source chunks and confidence metadata; insufficient confidence can trigger a web search.
4. Code execution requires explicit authorization and passes through the authenticated sandbox API.
5. Security scans are handled separately by the scanner service; scanning does not authorize execution.
6. The UI displays answers, source links, scan findings or execution output.

### Technology stack

| Component | Technology |
|---|---|
| Agent orchestration | LangGraph, FastAPI, Pydantic |
| Local inference | Ollama, Qwen3:4b |
| Semantic retrieval | LanceDB, sentence-transformers/all-MiniLM-L6-v2 |
| Search | SearXNG, GitHub REST API |
| Static analysis | Bandit, Semgrep |
| Execution isolation | Kubernetes Jobs / hardened Docker containers |
| Audit trail | SQLite, SHA-256 hash chain |
| User interface | Streamlit |
| Containers | Docker, containerd |
| Cluster | k3s (single node) |
| Deployment packaging | Helm |
| GitOps | Argo CD Core |
| Networking | Traefik, CoreDNS, Kubernetes Services |
| Storage | Local registry and local-path persistent volumes |

## Quick start — Kubernetes (recommended deployment)

The automated setup targets **Windows with WSL2 and Ubuntu**. The underlying manifests are Kubernetes resources, but the Windows startup and networking scripts are platform-specific.

### Prerequisites

- Windows with WSL2 and an Ubuntu distribution named `Ubuntu`, with systemd enabled.
- Git and PowerShell.
- In Ubuntu: `curl`, `openssl` and `sudo`.
- Ollama installed on Windows and the `qwen3:4b` model downloaded.
- Docker Desktop configured for Linux containers when building images; it is not required for normal runtime once the local registry contains the application images.
- Administrator privileges for the host networking configuration, plus sudo access in Ubuntu.
- Internet access for the initial setup and external search.
- Sufficient CPU, RAM and disk space for the cluster, images and model.

For the full stack, **16 GB of host RAM and 8 logical CPUs are recommended starting points**, not certified minimum requirements. An 8 GB / 4-logical-CPU development laptop experienced CPU contention and temporary node unavailability during combined inference and cluster workloads.

### 1. Download the model and clone the project

With Ollama running, in Windows PowerShell:

```powershell
ollama pull qwen3:4b
ollama list

git clone https://github.com/MalakLH/Sourcely.git
cd Sourcely
```

Quit the Ollama desktop application after downloading the model. If it starts automatically, disable its automatic startup to avoid a conflicting listener on port 11434. Sourcely will start or reuse an appropriately reachable server.

### 2. Prepare Ubuntu and Docker Desktop

Open Ubuntu:

```bash
sudo apt update
sudo apt install -y curl openssl iptables
```

On a fresh installation, the setup script must build missing application images and push them to the local registry. Docker Desktop must be running for that step.

The registry uses HTTP on the local WSL node. If Docker Desktop refuses to push to it, discover the node address in PowerShell:

```powershell
$WslIp = ((wsl -d Ubuntu hostname -I).Trim() -split '\s+')[0]
$Registry = "${WslIp}:32000"
$Registry
```

In Docker Desktop → Settings → Docker Engine, add the exact address to the existing `insecure-registries` array and apply the settings. Preserve unrelated settings. If WSL restarts and its IP changes, update the address. Do not add an entire network range or commit machine-specific addresses.

### 3. Initialize the infrastructure

From the repository root, in an administrator PowerShell session:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
.\setup.ps1
```

The process-scoped policy is temporary and affects only this PowerShell session. Review scripts before running them.

The setup script:

1. Checks host and WSL prerequisites.
2. Configures and installs k3s if needed.
3. Installs Helm if needed.
4. Creates namespaces and deploys a persistent local registry.
5. Checks the registry for required application images and builds/pushes missing images.
6. Applies ConfigMaps, creates missing Secrets, and configures sandbox isolation and Ollama's Service.
7. Installs or checks Argo CD Core.
8. Validates the umbrella Helm chart and configures GitOps deployment.

Existing Secrets and registry configuration are preserved by the setup workflow. Existing image tags are reused; the script is not an automatic source-code rebuild mechanism.

> The setup workflow has been successfully rerun on the existing development cluster. A clean installation on a second machine remains a final acceptance test. Ensure the committed GitHub revision matches the local source and chart packages. If the initial run reports a registry push error, correct the Docker Desktop registry setting above and rerun setup.

### 4. Start Sourcely

From administrator PowerShell:

```powershell
.\start.ps1
```

Startup maintains an active WSL session, starts the cluster, checks the local registry, discovers the current network addresses, starts or reuses Ollama, refreshes the external Ollama endpoint, updates Windows port forwarding and waits for application deployments.

Open **[http://sourcely.localhost](http://sourcely.localhost)**.

Docker Desktop can be closed after the required images are available. Keep WSL running while Sourcely is in use.

### 5. Verify the deployment

In Ubuntu, from the project root:

```bash
sudo k3s kubectl get nodes
sudo k3s kubectl get pods,pvc,svc,ingress -n sourcely
sudo k3s kubectl get application sourcely -n argocd

sudo python3 scripts/verify_integration.py --backend kubernetes
```

For the additional real LLM explanation check:

```bash
sudo python3 scripts/verify_integration.py --backend kubernetes --llm-explanations
```

Run verification sequentially, preferably on a machine with adequate resources. A healthy UI endpoint alone does not prove functional backend integration.

### 6. Shut down

Finish active executions and requests first. From administrator PowerShell:

```powershell
.\stop.ps1 -TerminateWsl
```

The shutdown script stops the cluster and its managed Ollama process and optionally terminates the Ubuntu distribution. Persistent application volumes are preserved. Do not uninstall k3s, delete namespaces or PVCs, or unregister Ubuntu as part of routine shutdown.

## Kubernetes deployment architecture

```mermaid
flowchart LR
    Git["GitHub · main"] --> Argo["Argo CD Core"]
    Argo --> Chart["Umbrella Helm chart"]
    Chart --> Apps["sourcely namespace · 7 deployments"]
    Builder["Docker Desktop · build/push"] --> Registry["infra namespace · local registry"]
    Registry -->|"containerd pulls"| Apps
    Browser["Windows browser"] --> Proxy["Loopback port forwarding"]
    Proxy --> Traefik["Traefik"]
    Traefik --> Apps
    Apps -->|"Sandbox Job API"| Isolated["sandbox namespace · restricted Jobs"]
    Apps --> Data[("Application PVCs")]
    Apps --> Endpoint["Ollama Service / EndpointSlice"]
    Endpoint --> Host["Windows Ollama"]
```

### Namespaces and storage

| Namespace | Responsibility |
|---|---|
| `sourcely` | Trusted application services, application configuration and persistent data |
| `sandbox` | Temporary, restricted code execution Jobs |
| `infra` | Local container registry |
| `argocd` | GitOps reconciliation |
| `kube-system` | Cluster networking, storage and system components |

| Claim | Contents |
|---|---|
| `docs-data` | Documentation corpus and LanceDB vectors |
| `docs-model-cache` | Cached embedding model |
| `sandbox-ledger` | SQLite execution audit records |
| `registry-data` (infra) | Locally built container images |

Persistent volumes use local-path storage on the single node. Their contents survive normal pod replacement and cluster restarts, but they are not automatically backed up or replicated to another machine.

### Services

All application services except the UI ingress are accessed internally by other services in the Kubernetes deployment.

| Service | Internal port | Purpose |
|---|---:|---|
| ui-service | 8501 | Streamlit workspace and sandbox studio |
| agent-service | 8000 | LangGraph routing and API |
| sandbox-service | 8001 | Authorized execution and audit ledger |
| docs-service | 8002 | Documentation embeddings and retrieval |
| webguide-service | 8003 | Ranked web and repository results |
| scanner-service | 8004 | Static code analysis and optional explanations |
| searxng | 8080 | Metasearch |
| ollama | 11434 | Stable Service address for the host LLM |

The host address is discovered dynamically. Pods access the LLM through `http://ollama:11434`; the host's IP is published into the corresponding EndpointSlice during startup.

### GitOps and updates

The `sourcely` Argo CD Application tracks the GitHub repository's `main` branch and renders the umbrella chart in `infrastructure/kubernetes/charts/sourcely`.

For an application update:

1. Build the changed service image and assign a new, identifiable tag.
2. Push the tag to the local registry from Docker Desktop using the WSL node address (port 32000).
3. Update the image tag in the service's chart and any corresponding umbrella values override. Kubernetes pulls through `localhost:32000`.
4. Regenerate the packaged umbrella dependencies and lint the result in Ubuntu.
5. Commit and push both the changed chart source and refreshed dependency packages. Argo CD reconciles the Git revision to the cluster.

```bash
helm dependency update infrastructure/kubernetes/charts/sourcely

helm lint infrastructure/kubernetes/charts/sourcely --with-subcharts

sudo k3s kubectl get application sourcely -n argocd
```

Do not upgrade or uninstall historical individual Helm releases once Argo CD is managing the same workloads. Do not manually change long-lived application resources without committing the desired state. Automatic pruning is intentionally disabled in this local deployment to reduce accidental deletion risk; it is not a substitute for backups.

## Alternative deployment — Docker Compose

Docker Compose remains useful for local service development or testing without Kubernetes. Avoid running both complete stacks at the same time on a constrained machine.

Prerequisites: Docker and Docker Compose, Ollama with the model available, Git and Python for local utilities.

From the repository root (Bash):

```bash
cp .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Set the required values in `.env`, including `SEARXNG_SECRET` and a shared, nonempty `SANDBOX_API_KEY`. Generate independent secrets. Keep credentials out of Git and configure the Ollama endpoint for the Compose environment.

```bash
docker compose -f infrastructure/docker/docker-compose.yml up --build -d
docker compose -f infrastructure/docker/docker-compose.yml ps
```

Open **[http://localhost:8501](http://localhost:8501)**. The Docs Service automatically ingests its bundled sample documentation when the vector store is empty. Check `/stats` before triggering any additional ingestion; an optional explicit reindex, if needed, uses the documented ingestion API.

```bash
curl http://localhost:8002/stats
```

Shut down without removing volumes:

```bash
docker compose -f infrastructure/docker/docker-compose.yml down
```

## Security architecture

### Execution isolation

The Agent API requires the explicit `execute_code: true` field and nonempty code for an execution request. Ordinary chat messages and security scans do not authorize sandbox execution.

The Agent and Sandbox Service authenticate internal execution requests using a shared token stored in a Kubernetes Secret. The service that creates Jobs is separate from the untrusted Job workload.

| Control | Kubernetes backend | Docker backend |
|---|---|---|
| Isolation boundary | Dedicated Job in the sandbox namespace | Dedicated container per execution |
| Network | Deny-all ingress and egress policy in sandbox namespace | No container networking |
| User | Non-root UID/GID 65534 | Non-root UID/GID 65534 |
| Privileges | No privilege escalation, capabilities dropped, runtime-default seccomp | Hardened non-root execution, dropped capabilities |
| Filesystem | Read-only root filesystem with designated writable temporary storage | Read-only root filesystem with temporary storage |
| Credentials | No service-account token in untrusted Jobs | No application credentials passed to user code |
| Resources | Job resource limits, namespace ResourceQuota and execution deadline | Container CPU, memory and PID limits and timeout |
| Authorization | Namespaced RBAC limits the trusted service's execution-management permissions; restricted Pod Security in sandbox | Authenticated Sandbox Service |

Static scanning is distinct from sandbox execution. The scanner accepts submitted code and rejects attempts to specify server-side paths or submit empty code.

### Cryptographic execution ledger

The sandbox records executions in a persistent SQLite ledger. Each record is linked cryptographically to its predecessor, allowing the verifier to detect inconsistent hashes and broken chains.

```bash
sudo k3s kubectl exec deployment/sandbox-service -n sourcely -- \
  python -c "from app.ledger.storage import ExecutionLedger; from app.ledger.integrity import verify_ledger; print(verify_ledger(ExecutionLedger('/data/execution_ledger.db')))"
```

The ledger is tamper-evident, not immutable or externally anchored. A party with unrestricted storage access could potentially rewrite the entire chain.

### Deployment boundary

Sourcely is designed as a local development and academic demonstration platform, not a hardened multi-tenant public service:

- The local registry uses HTTP without authentication.
- The UI ingress is HTTP and has no internet-facing authentication layer.
- Ollama is reachable through the WSL host address; do not expose it to untrusted networks.
- The single-node cluster and local volumes do not provide high availability.
- External search sends queries to third-party search providers.
- Mutable development image tags are used in the current local deployment; reproducible distribution should use immutable tags or digests.

Do not expose this deployment publicly without additional authentication, TLS, secure image distribution, backups and a review of the sandbox threat model.

## Testing and evaluation

### Unit and service integration tests

From the repository root, using the configured Python development environment:

```bash
(cd services/agent_services && python -m pytest tests/ -v)
(cd services/docs_service && python -m pytest tests/ -v)
(cd services/webguide_service && python -m pytest tests/ -v)
(cd services/scanner_service && python -m pytest tests/ -v)
(cd services/sandbox_service && python -m pytest tests/ -v)
```

Real integration tests require their corresponding services, model and dependencies to be running. Run the platform verification separately using the selected backend.

```bash
python scripts/verify_integration.py --backend compose
```

### RAG evaluation

```bash
cd evals
python run_eval.py
```

The evaluation suite uses a golden dataset to assess retrieval and grounded answer behavior.

### Validation status

The following results were observed on the development cluster in December 2026:

| Area | Observed result |
|---|---|
| Infrastructure setup | All eight setup stages completed on the existing cluster |
| Umbrella Helm chart | Eight charts linted, zero failures |
| GitOps adoption | Argo CD reported Synced / Healthy |
| Persistent storage | Application PVCs retained their identities across synchronization and restarts |
| Documentation | 136 indexed sample chunks, successful retrieval with source metadata |
| Web search | SearXNG-only, GitHub-only and combined search tests passed |
| Scanner | Bandit vulnerability detection and real Ollama explanations verified |
| Execution authorization | Eight negative API authorization tests passed locally |
| Authorized execution | Agent and UI integration demonstrated Python output `42` |
| Sandbox isolation | Kubernetes Job lifecycle and isolation controls tested |
| Execution ledger | Integrity verified after restarts, with 14 records checked in the latest successful verification |

**Acceptance testing remains open:** the complete 18-check Kubernetes suite has not yet passed in one uninterrupted run. The best observed run was 15/18 checks; failures coincided with CPU contention and temporary control-plane unavailability on the 8 GB / 4-logical-CPU development laptop. Wi-Fi and mobile hotspot comparisons both exhibited the instability. The individual checks and previous successful demonstrations do not substitute for a complete end-to-end acceptance run on an adequately provisioned machine.

Before the final demonstration, perform a fresh setup on a second machine, run the complete suite with `--llm-explanations`, validate browser interactions through Traefik, and verify the ledger and documentation corpus after a controlled restart.

### Demo scenario

1. Show all seven deployments ready and the Argo CD application synced and healthy.
2. In Agent Workspace, ask about Kubernetes Pods or readiness probes and inspect documentation citations.
3. Search for FastAPI tutorials and GitHub repositories and inspect source links.
4. In Sandbox Studio, execute `print(21 * 2)` using the explicit execution button and verify output of 42.
5. Scan a Python snippet containing `eval()`, inspect the Bandit finding, then optionally request a local LLM explanation.
6. Show that the execution Job is cleaned up and verify ledger integrity.

Only label the full integration suite as passed if the recorded run reports 18/18.

## Project structure

```text
Sourcely/
├── setup.ps1
├── start.ps1
├── stop.ps1
├── services/
│   ├── agent_services/
│   ├── docs_service/
│   ├── webguide_service/
│   ├── scanner_service/
│   ├── sandbox_service/
│   └── ui_service/
├── infrastructure/
│   ├── docker/
│   │   ├── docker-compose.yml
│   │   └── searxng/
│   └── kubernetes/
│       ├── argocd/
│       ├── charts/          # Seven service charts and Sourcely umbrella chart
│       ├── config/
│       ├── namespaces/
│       ├── ollama/
│       ├── registry/
│       ├── sandbox/
│       └── secrets/
├── docs/
│   └── adr/
├── evals/
│   ├── golden_dataset.json
│   └── run_eval.py
├── scripts/
│   ├── verify_integration.py
│   ├── verify_platform.ps1
│   └── test_tool_calling.py
└── README.md
```

## API documentation and development

With Compose running, interactive API documentation is available for:

- Agent: [localhost:8000/docs](http://localhost:8000/docs)
- Docs: [localhost:8002/docs](http://localhost:8002/docs)
- Web Guide: [localhost:8003/docs](http://localhost:8003/docs)
- Scanner: [localhost:8004/docs](http://localhost:8004/docs)

In Kubernetes, internal services are not exposed by the UI ingress. For local API debugging inside Ubuntu, use temporary port forwarding:

```bash
sudo k3s kubectl port-forward -n sourcely svc/agent-service 8000:8000
```

Then access `http://localhost:8000/docs` from the appropriate local environment. Stop the port-forward when finished.

Example local service development:

```bash
cd services/docs_service
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8002
```

Code quality checks (run in the appropriate development environment):

```bash
ruff check .
ruff format --check .
```

### Architecture decision records

- [001 — Monorepo Modular Monolith](docs/adr/001-monorepo-modular-monolith.md)
- [002 — Local LLM with Ollama](docs/adr/002-local-llm-ollama.md)
- [003 — LangGraph Orchestration](docs/adr/003-langgraph-orchestration.md)

### Troubleshooting

| Symptom | Action |
|---|---|
| Port 11434 occupied | Quit the native Ollama desktop app if it is bound only to loopback, then rerun startup. |
| Browser cannot reach sourcely.localhost | Rerun the administrator startup script to refresh WSL addresses and Windows port forwarding. |
| Registry push fails | Verify the current WSL node IP, the exact Docker Desktop HTTP registry setting and registry health. |
| Application shows ImagePullBackOff | Verify the desired tag exists in the registry and matches committed chart values. |
| LLM requests take a long time or containers restart | Check host resource usage; avoid concurrent heavy tests or running both Compose and Kubernetes. |
| Argo CD is OutOfSync | Inspect Application conditions and compare the committed chart revision to the running manifests. |

Useful diagnostics:

```bash
sudo k3s kubectl get pods -A
sudo k3s kubectl get events -n sourcely --sort-by=.lastTimestamp
sudo k3s kubectl get application sourcely -n argocd
sudo k3s kubectl top nodes
sudo k3s kubectl top pods -A
free -h
```

The development cluster was tested with k3s `v1.37.2+k3s1`, Helm `v3.22.2` and Argo CD Core `v3.6.7`. The setup script is the source of truth for installation options and versions.

## License

MIT License — see [LICENSE](LICENSE).
