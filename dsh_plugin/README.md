# OpenOntology Builder (`dsh-openontology-builder`)

Self-contained DeepSeek Harness (DSH) plugin bundling the inline Canvas UI cards, MCP server connector, `ontology-builder` skill, clean starter templates, and an automatic cross-platform Python engine supervisor (Windows, macOS, Linux).

## Windows Quick Start

1. Ensure [uv](https://docs.astral.sh/uv/) (recommended) or Python >= 3.11 is available:
   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```
2. Install the plugin tarball once:
   ```powershell
   dsh plugin --profile web add C:\Downloads\dsh-openontology-builder-0.1.0.tgz
   ```
3. Start DSH with one command:
   ```powershell
   dsh web
   ```

## macOS / Linux Quick Start

```bash
dsh plugin --profile web add /path/to/dsh-openontology-builder-0.1.0.tgz
dsh web
```

## Storage & Logs

- Persisted models & SQLite ledgers: `~/.openontology/ontologies` (`%USERPROFILE%\.openontology\ontologies` on Windows)
- Engine supervisor log: `~/.openontology/builder-engine.log`
- Optional environment variables (`.env`): reads `~/.openontology/.env` and `$DSH_HOME/.env`.
