# bethatghost

A cryptographically-constrained agentic communication orchestrator.

bethatghost schedules and executes outbound communications (SMS, voice calls, agent-to-agent HTTP) under strict policy enforcement. Every outbound action is validated by the **Kernel** (Ed25519 policy engine) against a user-signed manifest before being dispatched.

## Architecture

```
bethatghost/
├── orchestrator/   # Async task scheduler and dispatch loop
├── kernel/         # Policy engine — validates and signs payloads (Ed25519)
├── services/       # Communication drivers: SMS, voice (Twilio), A2A (HTTP)
├── vault/          # Mock vault server for local development
├── shared/         # Shared types (ExecutionResult)
└── tools/          # CLI utilities (keygen)
```

## Quick Start

### Local (no Docker)

```bash
git clone https://github.com/you/bethatghost
cd bethatghost
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env       # fill in your values
.venv/bin/python -m vault.mock_vault_server &   # start mock vault
.venv/bin/python -m orchestrator.main           # start orchestrator
```

### Docker Compose

```bash
cp .env.example .env   # fill in TWILIO_*, KERNEL_*, etc.
docker compose up --build
```

## Keypair Setup

```bash
# Generate user keypair (you sign the manifest with this)
python tools/keygen.py gen-user

# Generate kernel keypair (orchestrator signs payloads with this)
python tools/keygen.py gen-kernel

# Edit manifest.json from the example, then sign it
cp manifest.json.example manifest.json
# ... edit manifest.json with your phone numbers, intents, time windows ...
python tools/keygen.py sign-manifest

# Add to .env:
#   USER_PUBLIC_KEY_B64=<contents of user_public.key>
#   KERNEL_PRIVATE_KEY_B64=<contents of kernel_private.key>
#   BETHATGHOST_KERNEL_PUBLIC_KEY=<contents of kernel_public.key>
```

## Environment Variables

See `.env.example` for a fully documented list of all variables.

## Security Model

- **User** signs a `manifest.json` defining allowed intents, communication modalities, recipient lists, and time windows.
- **Kernel** verifies the manifest signature on startup, then checks every task payload against the manifest before signing it.
- **Dispatcher** verifies the kernel's Ed25519 signature before routing to any communication driver.
- No outbound communication happens without a valid chain of signatures.
