<p align="center">
  <img src="https://raw.githubusercontent.com/tks18/personal-finance-etl/master/src/personal_finance_etl/presentation/assets/logo.png" width="155" alt="PFETL Core logo">
</p>

<h1 align="center">PFETL Core</h1>

<p align="center">
  <strong>Messy financial evidence in. Reconciled financial truth out.</strong>
</p>

<p align="center">
  Local-first financial data engineering, investment accounting, tax evidence and wealth analytics.<br>
  A desktop operator, a scriptable CLI and a connected analytics cockpit — all powered by one engine.
</p>

<p align="center">
  <a href="https://pypi.org/project/personal-finance-etl/"><img src="https://img.shields.io/pypi/v/personal-finance-etl?label=PyPI" alt="PyPI"></a>
  <img src="https://img.shields.io/badge/Python-3.13%2B-3776AB?logo=python&logoColor=white" alt="Python">
  <a href="https://www.gnu.org/licenses/gpl-3.0"><img src="https://img.shields.io/badge/License-GPL--3.0-blue.svg" alt="GPL-3.0-or-later"></a>
  <img src="https://img.shields.io/badge/Compute-Polars-CD792C" alt="Polars">
  <img src="https://img.shields.io/badge/Warehouse-DuckDB-FFF000?logo=duckdb&logoColor=000" alt="DuckDB">
  <img src="https://img.shields.io/badge/Control%20Plane-SQLite-003B57?logo=sqlite&logoColor=white" alt="SQLite">
  <img src="https://img.shields.io/badge/FIRE-Numba-00A3E0" alt="Numba">
  <img src="https://img.shields.io/badge/Data-Local--First-success" alt="Local First">
</p>

<p align="center">
  <strong>Status: Stable · Feature-frozen · Long-term maintenance 🔒</strong>
</p>

---

## Wait, this is still called an ETL? 😭

Technically, yes. Emotionally, that ship sailed a while ago.

PFETL started with a very normal problem: **financial files everywhere, financial clarity nowhere.**

One consolidation script later, there was a reconciled warehouse. Then investment accounting, tax evidence, a Control Plane, FIRE simulations, a desktop app and an analytics studio happened.

The scope evolved. The mission didn't.

**PFETL Core** turns scattered personal financial evidence into a reproducible, reconciled and queryable financial system. Put your statements in place, refresh the pipeline and get back to understanding your money.

It is the financial-truth engine of the [PFETL ecosystem](https://github.com/tks18/pfetl-analytics-studio), not another dashboard trying to reinvent the numbers.

> **Core computes the truth. Studio helps you understand it.**

[Get started](#get-started) · [Daily workflow](#daily-workflow) · [Financial engines](#financial-engines) · [CLI](#cli) · [Studio integration](#analytics-studio-integration) · [Architecture](#architecture) · [Maintenance](#maintenance-mode)

## Get started

### Windows — the native application experience

**Recommended:** grab the Windows x64 installer from [GitHub Releases](https://github.com/tks18/personal-finance-etl/releases/latest).

| Distribution                                           | Best for                                                                                       |
| ------------------------------------------------------ | ---------------------------------------------------------------------------------------------- |
| `PFETL-Core-<version>-windows-x64-setup.exe`           | Everyday Windows use — install once, Start Menu entry, optional desktop shortcut and user PATH |
| `PFETL-Core-<version>-windows-x64-portable.zip`        | Portable or isolated use — extract the entire folder                                           |
| [PyPI](https://pypi.org/project/personal-finance-etl/) | Python environments, automation and scripted workflows                                         |

The installer is per-user, so it does not require administrator privileges. The **Add to user PATH** task is selected by default and can be opted out. The frozen Windows distributions do not require a separate Python installation.

1. Download the installer for your version. Compare its SHA-256 digest against the accompanying `.sha256` file (PowerShell: `Get-FileHash -Algorithm SHA256 ".\PFETL-Core-<version>-windows-x64-setup.exe"`, replacing the version placeholder with your actual filename).
2. Install into the default local application directory or another suitable local directory. Keep the financial workspace and application binaries separate.
3. Launch **PFETL Core** from the Start Menu to open the desktop operator — no terminal window needed.
4. For CLI access, open a **new** PowerShell or CMD session after installation:

```powershell
where.exe pfetl
pfetl --version
pfetl --help
```

If more than one installation exists, `Get-Command pfetl -All` in PowerShell shows what the shell can resolve. Choose your intended installed or Python-environment executable explicitly when necessary.

The default layout is:

```text
%LOCALAPPDATA%\Programs\PFETL\Core\
└── bin\
    ├── PFETL.exe              # console CLI, also supports gui
    ├── PFETL Desktop.exe      # windowed desktop launcher
    └── _internal\             # shared Python/native runtime and resources
```

**Two entry points. One engine. One shared runtime.**

Core uses PyInstaller OneDir: the dependencies are installed or extracted once, rather than unpacked into a temporary directory on every command. Lightweight version/help commands also avoid eagerly importing the financial engine or GUI.

The result is less startup friction for both ordinary CLI use and Studio integration. Actual pipeline, database, and GUI workloads still take the time their work requires.

For portable use, extract the whole archive and run either launcher from the extracted folder. Do not move a single EXE away from its `_internal` directory. Portable packages do not register PATH automatically; invoke the console EXE with its full path or configure your own PATH.

**Upgrades:** allow any active refresh to finish and close Core and Studio before replacing or uninstalling a distribution. Use the new installer, or extract a complete new portable folder. Keep your configuration, statements, warehouse, snapshots and evidence in your configured financial workspace — not in the installed `bin` folder. You can store data in a synced folder while keeping binaries on a local SSD.

### Python / PyPI

Requires Python **3.13+**.

```bash
pip install personal-finance-etl
pfetl --version
pfetl
```

Use an isolated Python environment if you prefer. The terminal, module and desktop interfaces use the same underlying engine.

### Development checkout

```bash
git clone https://github.com/tks18/personal-finance-etl.git
cd personal-finance-etl
uv sync
uv run pfetl
```

## Daily workflow

The actual goal is not a complicated installation or a new architecture every month. It's a workflow you can come back to and trust.

1. **Set up once.** Open the Core desktop operator to create or select Settings and FinancialRules TOMLs. Configure sources, database paths and the financial policy appropriate to your evidence.
2. **Add evidence.** Put new statements and other inputs into their configured locations.
3. **Refresh.** Run the pipeline from Core, through its CLI, or from a compatible [Analytics Studio](https://github.com/tks18/pfetl-analytics-studio) installation.
4. **Understand.** Explore household cash flows, portfolio performance, net worth, tax evidence, FIRE projections and run history in Studio or your own SQL/BI tools.
5. **Repeat.** Use status, diagnostics, logs and snapshots when needed. Keep the system boring.

Install Studio separately when you want the visual cockpit; Core remains independently usable. The two applications share a financial contract, not a merged codebase.

For configuration changes, return to the Core desktop. For most ordinary refreshes and exploration, Studio can delegate execution back to Core.

## What Core actually owns

| System                   | Responsibility                                                           |
| ------------------------ | ------------------------------------------------------------------------ |
| Data engineering         | File identity, ingestion, incremental processing, Bronze / Silver / Gold |
| Financial engineering    | Cash flow, holdings, liabilities, reconciliation, tax evidence           |
| Quantitative engineering | FIFO, performance, benchmarks, FX, FIRE simulation                       |
| Operations               | Control Plane, telemetry, locks, diagnostics, snapshot and recovery      |
| Interfaces               | Desktop operator, unattended CLI, local Studio integration               |

Source evidence in. Validated and reconciled datasets out. No mandatory cloud backend or third-party financial database.

---

## The ecosystem

```mermaid
flowchart LR
    subgraph INPUTS["Evidence & External Data"]
        HH["Household SQLite"]
        FILES["CSV / Excel / Broker Files"]
        REF["Reference Data"]
        MKT["Market / Benchmark / FX"]
    end

    subgraph CORE["PFETL Core"]
        DISC["Discovery + Hashing"]
        CP[("SQLite Control Plane")]
        BRONZE["Bronze"]
        SILVER["Silver"]
        ENGINE["Finance / Tax / Quant / FIRE"]
        GOLD["22 Gold Marts"]
        OBS["Forensic Telemetry"]
        REC["Snapshot / Restore"]
    end

    subgraph CONSUMERS["Consumers"]
        DESKTOP["Core Desktop Operator"]
        CLI["PFETL CLI"]
        STUDIO["Analytics Studio"]
        SQL["DuckDB / BI / SQL"]
    end

    HH --> DISC
    FILES --> DISC
    REF --> DISC
    MKT --> ENGINE

    DISC --> CP
    DISC --> BRONZE
    BRONZE --> SILVER
    SILVER --> ENGINE
    ENGINE --> GOLD

    CORE --> OBS
    CORE --> REC

    GOLD --> STUDIO
    CP --> STUDIO
    OBS --> STUDIO

    GOLD --> SQL
    CORE --> CLI
    CORE --> DESKTOP
    DESKTOP -.->|Launch and supervise| STUDIO
    STUDIO -.->|Run pipeline| CLI
    STUDIO -.->|Open configuration| DESKTOP
```

---

## Financial engines

Five systems wearing one trench coat. The name may say ETL, but the work goes a little deeper.

### 1. Data engineering engine 🏗️

Files are not simply concatenated.

Core tracks them.

The Control Plane maintains:

- stable file identity;
- relative paths;
- content hashes;
- file categories;
- payload retention;
- first/last seen runs;
- last change;
- last synchronization;
- artifact lifecycle events.

Incremental runs can therefore reason about what changed instead of blindly rebuilding meaning from scratch.

That gives PFETL something spreadsheets tend to struggle with:

> memory.

---

### 2. Financial engineering engine 💸

The domain layer converts normalized records into actual financial concepts.

Household finance includes:

- income;
- active vs passive income;
- expenses;
- core vs non-core spending;
- transfers;
- operating / investing / financing cash flows;
- savings;
- liquidity;
- runway.

Wealth includes:

- assets and liabilities;
- book vs market net worth;
- net-worth attribution;
- liquid assets;
- drawdown;
- organic growth;
- market-return contribution;
- savings contribution;
- foreign exposure.

This is not simply “sum transactions by month.”

The goal is a coherent financial state.

---

### 3. Investment & quant engine 📈

Core handles investments from transaction evidence to portfolio-level analytics.

That includes:

- chronological FIFO lot matching;
- partial lot depletion;
- remaining cost basis;
- realized P&L;
- unrealized P&L;
- broker quantity reconciliation;
- current market value;
- XIRR;
- after-tax XIRR;
- benchmark XIRR;
- active return / alpha;
- drawdown;
- asset vs FX P&L attribution;
- concentration;
- portfolio breakdown by instrument, class, subtype, sector, industry, geography, country and currency.

The Gold layer publishes investment views at multiple grains so downstream consumers do not need to recreate portfolio truth.

---

### 4. Tax evidence engine 🧾

Tax in PFETL is evidence-first.

Core models:

- financial-year tax events;
- income heads and sub-heads;
- investment gains;
- ledger-derived events;
- estimated ledger tax;
- estimated investment tax;
- tax credits;
- indicative tax liability;
- indicative net tax payable;
- tax-estimate completeness;
- tax reconciliation;
- LTCG/STCG state;
- harvesting exposure.

A dedicated Gold reconciliation surface compares ledger and quant perspectives rather than pretending different evidence sources can never disagree.

Because tax confidence should come from reconciliation, not vibes.

---

### 5. FIRE simulation engine 🔥

PFETL does not reduce FIRE to:

```text
annual_spend * 25
```

and call it a day.

Core models:

- Lean FI;
- Coast FI;
- Target FI;
- current FI coverage;
- FI gap;
- savings velocity;
- current and future target corpora;
- deterministic projection;
- Monte Carlo simulation;
- P10 / P50 / P90 outcomes;
- reproducible simulation seeds;
- simulation input/model/result fingerprints.

Simulation provenance is persisted through the Control Plane so future-you can answer:

> “Why did the projected FI date change?”

instead of staring at two numbers from different months and questioning reality. 😂

---

### Financial Domain Methodology & Limitations

Core computes indicative analytical metrics under explicit, documented boundaries (not statutory tax filing advice):

- **Shared annual equity LTCG allowance:** Modelled at the single taxpayer/portfolio level per Indian financial year (April 1 boundary) using `Equity_LTCG_Exemption` and one canonical eligibility resolver (`classify_equity_ltcg_allowance_eligibility`). Applies strictly to qualifying domestic listed equity and domestic equity-oriented mutual funds (`TAX_TYPE == "equity"`, `TAX_SUBTYPE` in `{"listed", "direct", "direct_equity", "mf", "mutual_fund", "equity_mf"}`, `Holding_Type == "LTCG"`). Foreign/US equity, unlisted equity, debt, gold, SGB, REIT/InvIT, and short-term holdings do not receive this allowance. Unknown classifications remain `NULL` rather than defaulting to `0`. For open lots, incremental tax is allocated proportionally across positive eligible gains with deterministic 4-decimal residual rounding.
- **Gross event tax vs modelled annual realised tax:** Silver `df_f_tax_events.Estimated_Tax` preserves unmodified gross event-level estimates as audit evidence. In `gold.tax_financial_year_summary`, `Gross_Estimated_Investment_Tax` records the sum of gross event estimates, `Annual_Exemption_Adjustment` records the signed FY annual allowance/loss-offset adjustment, and `Total_Estimated_Investment_Tax = Gross_Estimated_Investment_Tax + Annual_Exemption_Adjustment` flows into `Total_Indicative_Tax_Liability` and `Indicative_Net_Tax_Payable`.
- **Realised FY liability vs dated liquidation exposure:** `gold.tax_financial_year_summary` reports annual realised FY flows and tax credits. Dated portfolio liquidation tax lives exclusively at `gold.investment_by_portfolio.Total_Tax_If_Sold` (closing-date grain). Legacy unrealised/harvest-savings alias columns on the FY summary have been removed. Analytics Studio consumers should read `Gross_Estimated_Investment_Tax` and `Annual_Exemption_Adjustment` from `gold.tax_financial_year_summary`, and dated liquidation tax from `gold.investment_by_portfolio.Total_Tax_If_Sold`.
- **Harvesting signals:** `Stepup_Eligible` marks individual domestic listed equity LTCG candidates under the remaining annual allowance (not a simultaneous tax-free sale batch). `Can_Harvest_Loss` marks loss candidates, not a rupee tax credit.
- **Maximum drawdown:** Portfolio and group `Max_Drawdown` is the cumulative running minimum of the signed current drawdown on the cash-flow-adjusted index (non-positive and monotonically non-increasing across continuous valid history). Instrument-level drawdown uses asset closing prices.
- **Liquidation-adjusted XIRR:** `After_Tax_XIRR` computes XIRR from recorded investment cash flows (gross historical disposals) plus the estimated tax-adjusted terminal value at the closing date. It is not the XIRR of fully post-tax historical cash flows. When `after_tax_val` is unavailable, `After_Tax_XIRR` is `NULL`.
- **FIRE conditional probability & assumptions:** Starting wealth uses market net worth minus a simplified equity LTCG haircut (distinct from portfolio liquidation tax allocation). `Probability_Of_Success_Pct` is retirement survival _conditional_ on reaching FI within the accumulation horizon and returns `NULL` when zero paths reach FI. `Months_To_FI_*` percentiles are conditional on hitting FI, and withdrawal statistics reflect surviving trajectories only.

---

## Bronze → Silver → Gold

PFETL uses an explicit analytical warehouse model.

### Bronze

Source-oriented ingestion.

The purpose of Bronze is preservation and reproducibility, not presentation.

### Silver

Normalized analytical truth.

Silver turns provider/file-specific structures into stable finance-oriented datasets.

### Gold

Consumer-ready analytical marts.

Core currently defines **22 Gold tables**, spanning:

#### Tax

- `tax_financial_year_summary`
- `tax_income_breakdown`
- `tax_reconciliation`

#### Wealth & household

- `wealth_asset_breakdown`
- `core_monthly_fact`
- `cashflow_expense_breakdown`
- `cashflow_income_breakdown`
- `wealth_fire_analytics`
- `forecast_budget_variance`
- `cashflow_efficiency_analytics`
- `cashflow_activity_summary`

#### Investments

- `investment_portfolio_summary`
- `investment_by_isin`
- `investment_by_subtype`
- `investment_by_class`
- `investment_by_instrument_type`
- `investment_by_sector`
- `investment_by_industry`
- `investment_by_portfolio`
- `investment_by_geo`
- `investment_by_country`
- `investment_by_currency`

These marts form the primary contract consumed by Analytics Studio.

---

## The Control Plane is where the boring magic lives ⚙️

DuckDB stores analytical truth.

SQLite stores operational memory.

The Control Plane currently includes:

| Table                           | Purpose                              |
| ------------------------------- | ------------------------------------ |
| `cp_file_registry`              | Stable source identity and lifecycle |
| `cp_file_payloads`              | Retained source bytes                |
| `cp_settings_snapshots`         | Canonical Settings snapshots         |
| `cp_rules_snapshots`            | Canonical FinancialRules snapshots   |
| `cp_runs`                       | Pipeline run state and provenance    |
| `cp_run_failures`               | Structured failures                  |
| `cp_artifact_run_events`        | Artifact lifecycle events            |
| `cp_external_provider_requests` | External provider telemetry          |
| `cp_run_sync_summaries`         | Synchronization outcomes             |
| `cp_simulation_runs`            | FIRE simulation provenance           |

Why bother?

Because a serious personal financial system should be able to answer:

- Which file produced this?
- When did it change?
- Which run processed it?
- Which Settings/Rules were active?
- Did the provider retry?
- Was the artifact healed?
- Was the run committed?
- Can the source evidence still be recovered?
- Which model inputs produced this simulation?

That is the difference between **data** and **operationally defensible data**.

---

## Reconciliation is not an afterthought

PFETL assumes disagreement is possible.

Good.

That means the system can explicitly reconcile things such as:

- statement quantities vs calculated investment lots;
- ledger investment activity vs quant-realized outcomes;
- tax ledger evidence vs investment-derived tax;
- warehouse state vs source evidence;
- expected vs observed artifacts.

The goal is not to make inconsistencies invisible.

The goal is to make them inspectable.

---

## Market data, benchmarks & FX 🌍

External market/provider infrastructure supports:

- market prices;
- benchmark histories;
- currency/FX rates;
- US-market data;
- provider retries;
- request telemetry;
- cache/retry behavior.

Provider requests are recorded in the Control Plane with:

- provider;
- entity;
- requested date window;
- attempt count;
- status;
- failure class;
- final error.

External data therefore participates in provenance instead of magically appearing inside a valuation.

Benchmark histories retain their own benchmark IDs even when multiple identities use the same provider ticker. Deduplication, date coverage, as-of matching and incremental extraction are isolated by identity when IDs are present. A shared ticker with conflicting currency mappings emits a warning; PFETL does not create a currency-converted price series merely by changing its currency label. Keep the benchmark master aligned with the actual provider quote currency.

---

## Settings & FinancialRules

PFETL deliberately separates **where the system runs** from **what financial policy means**.

### Settings

Strongly typed runtime/data configuration.

Examples include:

- file paths;
- database paths;
- provider/runtime settings;
- operational configuration.

### FinancialRules

Finance-domain policy.

The desktop editor exposes dedicated areas for:

- Household
- Investments
- Tax
- FIRE
- Mappings

These are validated typed models, not loose dictionaries thrown into a TOML file and wished good luck.

Both Settings and FinancialRules snapshots are retained in the Control Plane for run provenance.

---

## Desktop operator console 🖥️

Launch the windowed Windows shortcut, or run `pfetl` from a terminal. Both open the same CustomTkinter desktop operator.

It is an operations console, not the analytics dashboard.

Its job includes:

- configuration management;
- Settings editing;
- FinancialRules editing;
- pipeline execution;
- validation;
- system status;
- system information;
- logs;
- forensic event inspection;
- snapshot / restore operations;
- Analytics Studio lifecycle control.

The GUI and CLI use the same application/domain engine underneath.

No separate desktop business logic universe.

The desktop is also the configuration authority when Studio is your everyday cockpit. Open Core to edit Settings or FinancialRules, save the changes, and return to Studio for your next refresh. There is no second configuration editor or duplicate financial engine to keep in sync.

---

## CLI

The canonical command is `pfetl` (the console-enabled `PFETL.exe` in the installed Windows distribution). Use it from any working directory when the appropriate installation or Python environment is on PATH.

### Launch desktop operator

```bash
pfetl
```

or explicitly:

```bash
pfetl --gui
```

Launch with an exact Settings and FinancialRules pair (no recents fallback). Use absolute paths; quote paths containing spaces. For example, in Windows PowerShell:

```powershell
pfetl gui --config "D:\Finance\Settings.toml" --rules "D:\Finance\FinancialRules.toml"
```

All commands also work via Python module dispatch:

```bash
python -m personal_finance_etl --version
python -m personal_finance_etl run --config Settings.toml --rules FinancialRules.toml --cron
python -m personal_finance_etl gui --config Settings.toml --rules FinancialRules.toml
```

### Run pipeline

```bash
pfetl run --config Settings.toml --rules FinancialRules.toml
```

Run without confirmation:

```bash
pfetl run --config Settings.toml --rules FinancialRules.toml --auto
```

Scheduled/unattended execution:

```bash
pfetl run --config Settings.toml --rules FinancialRules.toml --cron
```

### Inspect system status

```bash
pfetl status --config Settings.toml
```

### Run diagnostics

```bash
pfetl doctor --config Settings.toml --rules FinancialRules.toml
```

### Inspect system metadata

```bash
pfetl info --config Settings.toml
```

### Snapshot

```bash
pfetl snapshot --config Settings.toml
```

### Restore

```bash
pfetl restore path/to/backup.zip --config Settings.toml
```

### Version

```bash
pfetl --version
```

---

## Snapshot & restore 🛟

A financial system without recovery is just confidence with good branding.

PFETL includes coordinated snapshot/restore infrastructure for the local databases.

This allows the operator to:

- create backup archives;
- validate restore targets;
- restore DuckDB / Control Plane state through supported workflows.

Recovery logic lives in dedicated application/infrastructure modules rather than being mixed into pipeline execution.

---

## Forensic observability 🔎

PFETL emits structured JSONL operational telemetry.

The observability contracts capture concepts such as:

- operation;
- component;
- event code;
- entity;
- severity;
- worker;
- batch;
- cache state;
- duration;
- structured context.

The desktop logs view and Analytics Studio can consume this evidence for debugging and run analysis.

The goal is not merely:

> “something failed.”

The goal is:

> “which operation, for which entity, during which run, under which configuration, and why?”

---

## Analytics Studio integration

**Two applications. One financial system.**

Core and [PFETL Analytics Studio](https://github.com/tks18/pfetl-analytics-studio) remain independently installable, with a deliberate two-way local execution contract. You can enter the ecosystem from either side.

| Start from Core                                   | Start from Studio                                                      |
| ------------------------------------------------- | ---------------------------------------------------------------------- |
| Edit Settings and FinancialRules                  | Select a profile and approved Core installation                        |
| Run the pipeline and inspect operational evidence | Run the pipeline, monitor live output and reload verified analytics    |
| Launch and supervise the Studio server            | Open the Core desktop for configuration                                |
| Switch to financial exploration in Studio         | Review Core Doctor, Status and System Info without leaving the cockpit |

### Core → Studio

The desktop operator can resolve and remember Studio installations, launch, stop or restart the local server, open the browser, poll readiness, capture logs, and track when the configured profile requires a restart.

Core passes the exact active profile pair to its managed Studio instance, together with the owner marker `PFETL_STUDIO_OWNER=core-v1` and parent executable, launch mode and PID hints. Studio can validate and pin the launching Core installation rather than asking you to select another one. On Windows it can also attempt to switch focus back to the existing Core desktop.

The parent-executable handoff distinguishes the **command endpoint** from the **live desktop process PID**. When Core is running from `PFETL Desktop.exe`, Studio receives the same bundle's console `PFETL.exe` for version checks and delegated commands while using the actual desktop PID to focus the window. Source and Python virtual-environment invocations retain their interpreter paths, including symlinked environments.

### Studio → Core

For day-to-day refreshes, run Core directly from Studio. Behind the button is the same CLI you can run manually:

```bash
pfetl run --config Settings.toml --rules FinancialRules.toml --cron
```

Studio passes absolute profile paths, captures bounded live CLI output, and verifies the committed publication, producer version and analytical compatibility before reporting success and automatically reloading the workspace.

Configuration stays in Core. Studio can launch the exact profile in the desktop operator with:

```bash
pfetl gui --config Settings.toml --rules FinancialRules.toml
```

The Pipeline Control & Diagnostics console also exposes Core's existing `doctor`, `status` and `info` commands. No new remote execution API, duplicate engine or embedded financial logic.

### Fast, local interoperability

The dual-launcher distribution keeps terminal output reliable and desktop launches quiet. Core discovers available Studio installations through supported explicit, bundled, installed, PATH and development/Python routes. Recognized dual-launcher Studio bundles use the companion console executable to run the server, while legacy supported launch targets remain usable.

Core owns its managed Studio server lifecycle. The normal stop, restart and exit paths respect the active refresh interlock. Windows process creation suppresses a separate console for managed launches, and the owned-process cleanup mechanism helps prevent leftover Studio server processes on host exit. Always finish the active refresh before closing an application.

No always-on service, remote execution platform or second financial engine is needed for this workflow.

### Local operating contract

- Studio reads DuckDB, Control Plane SQLite, Settings, FinancialRules, forensic logs and pipeline lock state. It does not write the financial stores or edit profile TOMLs directly.
- Core owns all delegated financial writes and the existing `pipeline.lock`.
- Managed hosts share a separate, non-destructive `<runtime_file>.refresh.lock` interlock to refuse stop/restart/exit during delegated refresh and guard competing Core operations.
- In unattended `--cron` mode, both configuration paths must be explicit, readable, valid TOML files with no interrupted-save marker. Exit 0 indicates reported completion; failures and aborts return nonzero.
- Studio checks producer compatibility and publication freshness separately from executable version. A successful process exit alone is not sufficient to claim a successful analytical refresh.
- Use one pipeline run at a time. Finish the active refresh before switching profiles, editing the profile pair or initiating another Core operation.

So the ecosystem feels integrated without collapsing into one giant package.

> **The engine stays the engine. The cockpit stays the cockpit. Your daily workflow gets simpler.**

---

## A tiny public API on top of a very non-tiny system

The top-level package intentionally exposes a small, lazily loaded public surface:

```python
from personal_finance_etl import (
    PersonalFinanceEngine,
    DesktopApp,
    main_cli,
    run_app,
)
```

`PersonalFinanceEngine` provides application-level operations such as:

- config/rule load, save and validation;
- system status;
- system information;
- doctor;
- snapshot/restore;
- synchronous/asynchronous pipeline execution;
- logs;
- Analytics Studio lifecycle.

Consumers should not need to wire infrastructure internals manually.

---

## Architecture

```text
src/personal_finance_etl/
├── contracts/          # Canonical protocols and cross-layer data contracts
├── config/             # Settings + typed FinancialRules
├── domain/             # Pure financial logic
│   ├── common/
│   ├── household/
│   ├── investments/
│   │   ├── lots/
│   │   ├── performance/
│   │   ├── portfolio/
│   │   ├── reconciliation/
│   │   ├── transforms/
│   │   └── valuation/
│   ├── tax/
│   ├── wealth/
│   ├── fire/
│   │   └── simulation/
│   └── market/
├── infrastructure/
│   ├── control_plane/
│   ├── warehouse/
│   ├── providers/
│   ├── observability/
│   ├── recovery/
│   ├── filesystem/
│   ├── configuration/
│   ├── preferences/
│   ├── operator/
│   └── studio/
├── application/
│   ├── ingestion/
│   ├── investments/
│   ├── tax/
│   ├── wealth/
│   ├── recovery/
│   └── pipeline/
├── bootstrap/          # Dependency composition
└── presentation/
    ├── cli/
    ├── desktop/
    └── observability/
```

The important dependency rule is boring and intentional:

```text
presentation
     ↓
application
     ↓
domain ← contracts/config
     ↑
infrastructure

bootstrap wires the concrete pieces together
```

Domain logic does not need to know that CustomTkinter, DuckDB, SQLite or yfinance exist.

That is the point.

---

## Stack

| Responsibility          | Technology                                  |
| ----------------------- | ------------------------------------------- |
| Analytical compute      | Polars                                      |
| Warehouse               | DuckDB                                      |
| Control Plane           | SQLite                                      |
| Arrow interchange       | PyArrow                                     |
| Spreadsheet ingestion   | fastexcel / openpyxl                        |
| Financial models        | Pydantic                                    |
| TOML editing            | tomlkit                                     |
| Portfolio returns       | pyxirr                                      |
| FIRE acceleration       | Numba                                       |
| Market / benchmark / FX | yfinance                                    |
| Desktop UI              | CustomTkinter                               |
| CLI                     | Rich + argparse                             |
| Locking                 | filelock                                    |
| Packaging               | Hatchling / PyInstaller OneDir / Inno Setup |
| Quality                 | Ruff / Mypy / Pyright / Pylint / Pytest     |

Python requirement:

```text
Python 3.13+
```

### Build Windows distributions

On a Windows development machine, install the project dependencies and Inno Setup. The packaging helper discovers the compiler, or you can set `ISCC_PATH` to the compiler executable.

```powershell
uv sync
uv run poe build:windows
```

This builds the OneDir payload, validates both launcher subsystems and the console version, then compiles the installer and ZIP with SHA-256 checksums. The Windows bundle lives in `dist/windows/PFETL/` and the release assets in `dist/windows/release/`.

For individual steps:

| Task                         | Output                         |
| ---------------------------- | ------------------------------ |
| `uv run poe build`           | Shared OneDir bundle           |
| `uv run poe build:installer` | Installer from verified bundle |
| `uv run poe build:portable`  | ZIP from verified bundle       |

The Windows distribution and PyPI wheel/sdist remain independent release formats. No financial data, machine-specific configuration or workspace artifacts belong inside the application distribution.

---

## Quality gates

This project has no interest in “works on my machine” as a release strategy. 😌

Fast gate:

```bash
uv run poe audit-fast
```

Full gate:

```bash
uv run poe audit-full
```

Full quality includes:

- Ruff lint;
- Ruff format;
- Mypy;
- Pyright;
- Pylint;
- Pytest.

Documentation audit:

```bash
uv run poe audit-docs
```

The repository also ships Git hooks and release tooling around the same quality model.

---

## Testing philosophy

The test suite focuses heavily on financial and operational truth rather than UI screenshot volume.

Major test areas include:

- household golden outputs;
- investment FIFO golden outputs;
- tax / FX / benchmark golden outputs;
- wealth / FIRE golden outputs;
- pipeline E2E;
- operational integrity;
- system / logs;
- Analytics Studio integration;
- Settings editor;
- FinancialRules editor;
- lightweight startup imports, dual-launcher resolution, PE subsystem checks and parent-host handoff.

Windows installer lifecycle, shortcuts, PATH ownership, native GUI behavior and cross-process integration also need native Windows smoke tests. Source-level tests and PyPI CI alone do not establish those results.

That balance is intentional.

A personal-finance engine is only useful if its calculations remain boringly reproducible.

---

## What PFETL is not

PFETL Core is **not**:

- a cloud budgeting SaaS;
- a bank-account aggregation service;
- a generic workflow orchestrator;
- a generic data platform;
- an AI financial adviser;
- a dashboard product;
- a replacement for professional tax/legal advice.

It is a local personal financial systems engine.

Specific inputs, explicit rules, reproducible outputs.

---

## Why keep it local?

Financial data is unusually personal.

There is no architectural law saying your entire financial history has to be uploaded to somebody else's infrastructure merely because you want analytics.

PFETL's default answer is simpler:

```text
your files
your rules
your machine
your database
your evidence
```

External providers are used where market/benchmark/FX data is actually needed.

The financial system itself remains yours.

---

## Maintenance mode

Core has reached its feature-complete baseline: bidirectional Studio integration, benchmark identity hardening, responsive CLI startup and a proper Windows installation experience. The roadmap is now **long-term maintenance**.

That does not mean dead.

It means:

> the architecture already supports the product it was built to support.

Changes are appropriate when they address:

- bugs;
- finance/tax correctness;
- data-source compatibility;
- market/provider compatibility;
- Python/dependency/security maintenance;
- Analytics Studio contract compatibility;
- repeated operational pain discovered in real use.

Changes are **not** automatically justified because:

- a new architecture pattern exists;
- another abstraction could be introduced;
- a framework looks shinier;
- one more domain could theoretically be modeled;
- the code has been stable for too long and that feels suspicious. 😂

Stability is allowed to be the feature.

Success is a clean run, reconciled outputs, a verified publication, and another month of useful financial history. The best measure of the product is how well it quietly serves its purpose — not how often the code changes.

**The next roadmap is real-world use, not another architecture programme.**

Install once. Refresh when needed. Reconcile, understand, repeat. Let the system simplify your financial life — not become another full-time job.

---

## The PFETL family

### PFETL Core

**This repository**

Financial truth, ingestion, reconciliation, tax, quant, wealth, FIRE, lineage and operations.

### PFETL Analytics Studio

[GitHub](https://github.com/tks18/pfetl-analytics-studio)

Read-only analytics, financial storytelling, charts, Explorer, reports, evidence and forensics on top of Core outputs — plus a local execution and diagnostics console that delegates pipeline work back to Core.

The contract is simple:

> **Core computes the truth. Studio helps you understand it.**

---

## Author

Built by **[shan.tk (Sudharshan TK)](https://github.com/tks18)**.

Companion project:

**[PFETL Analytics Studio](https://github.com/tks18/pfetl-analytics-studio)**

---

## License

Licensed under the **GNU General Public License v3.0 or later (GPL-3.0-or-later)**.

See [LICENSE](LICENSE).

---

<p align="center">
  <strong>Your money. Your rules. Your machine. Reconciled.</strong> 🔒📊
</p>
