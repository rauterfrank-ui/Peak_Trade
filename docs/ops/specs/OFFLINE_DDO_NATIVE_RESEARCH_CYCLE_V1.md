# Offline DDO and native research cycle

## Regulärer Lernstart

`./scripts/pt -m scripts.ops.run_recurrent_offline_research_v1 --campaign <Kampagnendatei>` verarbeitet einen im eigenen Lernverzeichnis gespeicherten DDO-Plan. Der Lernprozess benötigt die ursprüngliche Entscheidung, ihre spätere Messung, das Forschungsprofil, Kursdaten und die Backtest-Konfiguration. Das Instrument stammt aus der gebundenen Entscheidung. Die Suche bewertet Forschungshypothesen innerhalb dieses Auftrags.

```json
{
  "schema_version": "independent_learning_campaign.v1",
  "state": "/absoluter/pfad/zum/lernverzeichnis",
  "cycle": "fall-01",
  "plan_digest": "<SHA-256 des eigenen DDO-Plans>",
  "profile": "eingang/forschungsprofil.json",
  "bars": "eingang/bars.csv",
  "config": "eingang/backtest.json"
}
```

Das Profil verwendet `observed_surface=UNOBSERVED` und eine leere Liste `gap_dimensions`. Damit bleibt der externe Vergleich offen. Die eigene N-Bars-Messung, die native Versuchsmessung und die anschließende Meta-Auswahl behalten ihre eigene Bedeutung. Der DDO-Offline-Supplier kennzeichnet seine Evidenz als synthetisch. Netzwerkbetrieb und echter Handel benötigen eigene Betriebsnachweise.

Der reguläre Start liest keine Testarchive. Eine eigene synthetische Kursmessung trägt ausdrücklich `NO_FILL` und `NO_EXECUTION`. Für Testdaten gilt die [gesonderte Archivschnittstelle](#schnittstelle-vom-testarchiv-ins-offline-lernen).

### Wirtschaftlicher Vergleich auf einem zurückgehaltenen Markttag

Der Lernlauf mit wirtschaftlicher Bewertung verwendet dieselbe unabhängige Kampagnendatei. Im eigenen Lernverzeichnis enthält `market-holdout` genau eine archivierte öffentliche ETH-USDT-SWAP-Tageslieferung gemäß `scheduled_research_market_data_v1`. Der Aufrufer gibt den vor der Messung ausgewählten Inhaltsdigest von `source.json` an, berechnet mit `digest_v1` über das gelesene JSON-Objekt. Der Lauf arbeitet vollständig offline.

```bash
./scripts/pt -m scripts.ops.independent_learning_economics_v1 \
  --campaign /absoluter/pfad/kampagne.json \
  --holdout-manifest-digest "$MARKET_MANIFEST_DIGEST"
```

`independent_learning_paired_economics.v1` bewertet die beiden ursprünglichen MA-Crossover-v1-Versuche in der GVEF-Reihenfolge. Der erste gemessene Suchversuch ist die Referenz, der zweite der Kandidat. Der UTC-Markttag muss nach dem deklarierten Auswahl- und Bewertungszeitpunkt und nach beiden Suchdatensätzen beginnen. Der Lernschritt friert Paar, Quellstand und Marktdigest in `economic-plan.json` ein. Ein Neustart mit denselben Eingängen berechnet den Vergleich erneut und prüft den gespeicherten Beleg. Eine andere Lieferung erfordert einen eigenen Versuchsplan.

Beide Varianten starten flat mit gleichem Anfangskapital und einer Kontraktgröße von einem nativen linearen Kontrakt im Long-Zustand. Die Kontraktmetadaten bestimmen dessen ETH-Menge. Das Originalsignal verbraucht finale Schlusskurse. Ein Zustandswechsel wird zum nächsten Minutenschluss mit modellierter Halbspread-, Slippage- und Takergebühr bewertet. Um 23:59 UTC wird eine noch offene Position geschlossen. Die realisierte Fundingrate wird zum Abrechnungstermin auf die zuvor gehaltene Menge und den finalen Minutenschluss des Markpreises angewendet. V1 setzt drei belegte Achtstundentermine voraus. Das feste Engagement dient dem Parametervergleich und bildet die Produktionsgrößenrechnung nicht ab.

Die Zeitreihe jedes Originalversuchs muss dieselbe Minutenauflösung haben. Ein gleitender Durchschnitt über 100 Stunden und einer über 100 Minuten bewerten verschiedene Horizonte. Die nativen Instrumentmetadaten und die kanonische Identität im Lernbeleg müssen auf denselben linearen ETH-Kontrakt mit USDT-Abrechnung führen.

`economic-comparison.json` enthält je Versuch Brutto- und Netto-PnL in USDT, Kosten, Funding, Drawdown und den Nettoertrag relativ zum Anfangskapital. Die primäre Differenz ist Kandidat minus Referenz in USDT. Die beiden Perzentile aus 4.096 gepaarten Ziehungen von Stundenblöcken beschreiben die Empfindlichkeit gegenüber der Zusammensetzung dieses Tages. `COMPARED` bestätigt die Rechnung für das gebundene Paar, auch bei Gleichstand oder Verlust. Aussagen über zukünftige Profitabilität, den generellen Nutzen des Lernens und produktives Apply besitzen eigene Voraussetzungen.

### Rückführung eines modellierten wirtschaftlichen Vergleichs

Der wirtschaftliche Aufruf speichert einen eigenen GVEF-Beleg als `offline-pair.json` im Verzeichnis `gvef`. Für ein abgeschlossenes Archiv reproduziert derselbe Aufruf mit `--attest-archived` die Rechnung aus dem ursprünglichen Paar und den archivierten Marktseiten. Die erste Bestätigung legt ihre Kenntniszeit fest. Der Systembeleg und sein wirtschaftliches Gesamturteil behalten ihren ursprünglichen Inhalt.

Eine neue unabhängige Kampagne kann in `prior_pair` den absoluten Lernzustandspfad `state`, den ursprünglichen `cycle`, die `system_receipt_id` und die UTC-Zeit `meta_at` vor der neuen Suche angeben. Dadurch erhält Meta die beiden ursprünglichen Versuchsmessungen. Mit der zusätzlichen `offline_pair_receipt_id` erhält Meta auch die nachgerechnete Tagesbewertung. Der neue Versuch verwendet einen späteren Minuten-Datensatz, dasselbe Instrument, dieselbe Strategieversion und die Referenzparameter als gemeinsamen Vergleich. Umfasst das Intervall aus Stundenblöcken die Null, priorisiert Meta eine erneute Untersuchung der ursprünglichen Kandidatenparameter im deklarierten Suchraum. Das Intervall beschreibt ausschließlich die Variation innerhalb des untersuchten Tages. Das Ergebnis trägt die Bedeutung eines modellierten Offline-Vergleichs. Die externe Ausführungsbeobachtung bleibt offen.

Für eine gemeinsame Bewertung dreier Tage gibt die Kampagne neben dem einzelnen Beleg in `prior_pair.additional_days` genau zwei weitere Quellen mit jeweils `state`, `cycle` und `offline_pair_receipt_id` an. Jeder Beleg wird aus seinen eigenen archivierten Marktdaten reproduziert. Alle drei müssen vor der Meta-Entscheidung verfügbar sein und dasselbe geordnete GVEF-Paar, dieselbe Instrumentidentität und dieselben Modellkonditionen binden. Der neue Forschungsdatensatz beginnt nach allen drei UTC-Markttagen.

GVEF speichert die drei Tagesbezüge mit den separaten Nettoergebnissen und ihren Summen in USDT. Jeder Tag beginnt flat bei eigenem Startkapital. Als Empfindlichkeitsprüfung bildet GVEF drei Differenzen aus jeweils zwei verbleibenden Tagen. Wenn deren Spannweite null einschließt, priorisiert Meta eine weitere Messung des Kandidaten. Die Regel ist deskriptiv. Tagesgewichte, ein über mehrere Tage fortgeschriebenes Konto, statistische Konfidenz und eine produktive Freigabe lassen sich aus diesen Summen nicht ableiten.

## Fachliche Zuordnung und historische Nachweise

Das Selbstlern-Universum umfasst DDO-Lernen und Meta-Learning. Das Optimierungsuniversum führt die übergeordnete Parametersuche aus und liefert gemessene Versuchsergebnisse zurück. GVEF prüft den erklärten Vergleich. Maßgeblich für die ursprüngliche Konstruktion sind insbesondere §§ 4, 12, 15, 18, 22 und 25 des [archivierten Learning Master Runbooks](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt).

1. **Originalentscheidung → spätere Messung.** Instrument, Sitzung, Zyklus und Decision-Referenz identifizieren die damalige Entscheidung. Im ETH-Paper-Lauf liefert eine abgeschlossene simulierte Position ihren Netto-PnL in der Quotewährung. Im ETH-Shadow-Lauf liefern zwei finale Stundenbars einen dimensionslosen Markpreis-Logreturn. Der Entscheidungszeitpunkt stammt vom Core. Die Bereitstellung der Marktdaten und der Eintritt in den Entscheidungszyklus haben eigene Zeitstempel.
2. **DDO → Selbstlernen → Optimierung.** DDO bindet das Outcome über Evaluation und Attribution an dieselbe Entscheidung. Der persistierte LearningState trägt den Evidence-Export. Die Optimierungsaufnahme prüft dessen Identität, Semantik und Zulässigkeit. Der Forschungsauftrag ergänzt Datensatz, Kenntniszeit, Strategieversion, Vergleichsbasis und Parameterraum. Das Maß für die spätere Kandidatenbewertung stammt aus der Ausführung dieses Auftrags.
3. **Optimierung → Meta-Learning → nächste Suche.** Die native Forschung speichert Parameter, Messung, Experimentidentität und Herkunft. Meta verarbeitet diese Versuchsevidenz mit der gespeicherten Policy. Die nächste Suche bindet eine tatsächlich verwendete Vorschlagsidentität. Bereits getestete Parameterbereiche werden zusätzlich als Suchabdeckung geführt. Ein neuer Parameterwert wird erst durch sein eigenes Ausführungsartefakt zum gemessenen Versuch.
4. **Versuchspaar → GVEF → Folgeversuch.** Die Evaluation bindet Baseline und Kandidat in ihrer Reihenfolge, Originalmessungen, Prüfplan, Softwarestand und erforderliche Domänenbelege. Der Kampagnenworker prüft die gespeicherte Entscheidung über die Fortsetzung. Ein mechanischer Pass erlaubt im gebundenen Profil genau eine weitere Suche. Deren Ergebnis kann eine Messung oder ein ausgeschöpfter Suchraum sein. Bei gesperrter Evaluation bleibt der Folgeversuch angehalten. Der [lesende Prüfer](../../../src/experiments/learning_research_chain_readback_v1.py) verfolgt diese Identitäten vor der Veröffentlichung des Kampagnenabschlusses und beim Wiederlesen.
5. **Kandidat → unabhängiger Shadow-Vergleich → Reality Gap → nächste Hypothese.** Hierzu braucht es dasselbe Experiment, vergleichbare erwartete und beobachtete Größen, Einheiten, Horizont und eine gebundene Bewertungspolitik. Der November-Paper-Beleg schloss den Vergleich des Gebührenmodells mit 5 Basispunkten auf beiden Seiten. Beim Shadow-Forschungsjob blieb dieser Teil offen. Ein Vorschlag oder ein mechanischer GVEF-Pass erteilt keine Freigabe für eine produktive Parameteränderung.

### Historische Referenz und Taktung

Die Paper- und Shadow-Läufe vom 14. November 2026 lieferten jeweils drei native Messungen und einen gemessenen Folgeversuch. Die Versuche umfassten die MA-Parameter 10/30, 10/40 und 10/20. Meta gab in beiden Jobs null Parameterempfehlungen aus. Die gespeicherte Suchabdeckung führte zu weiteren Versuchen. Ein separater [Kontrolltest](../../../tests/experiments/test_canonical_research_result_to_meta_input_v1.py) prüft bei gemessener Überanpassung, dass ein Vorschlag die tatsächliche Auswahl des Parameterbereichs ändert. Die Wirtschaftlichkeitsbewertung blieb gesperrt. Der separate Vergleich vom 15.–16. November lieferte technische Vergleichsevidenz bei null Fills. [Rekurrente Forschung #7276](https://github.com/rauterfrank-ui/Peak_Trade/pull/7276) · [Kandidatenvergleich #7277](https://github.com/rauterfrank-ui/Peak_Trade/pull/7277) · [Unabhängiger Shadow und Futures-Abrechnung #7281](https://github.com/rauterfrank-ui/Peak_Trade/pull/7281)

Für den damaligen Kampagneneingang war der lokale LaunchAgent `de.peaktrade.offline-research.v1` mit einem Intervall von 300 Sekunden eingerichtet. Eine isolierte Slotkampagne hat ihren eigenen Quell- und Zustandsbereich. Der GitHub-Workflow PR-J läuft laut Cron täglich um 16:23 UTC und prüft mit Fixtures die Shadow-/Paper-Bereitschaft. Beide Takte haben unterschiedliche Eingaben und Ergebnisse. [Workflow](../../../.github/workflows/prj-scheduled-shadow-paper-features-smoke.yml) · [Einrichtung #7286](https://github.com/rauterfrank-ui/Peak_Trade/pull/7286)

The entry point consumes a completed offline DDO plan and a bounded research
profile or request. It verifies the original DDO state and O4 measurement, exports
LearningEvidence and passes it to the canonical optimization intake. The intake
acknowledges evidence eligibility. The declaration supplies the strategy,
parameter regions, dataset and experimental context.

```bash
./scripts/pt scripts/ops/run_offline_ddo_learning_follow_up_v1.py \
  --root /absolute/offline-state --cycle case-2 research --plan-digest "$plan_digest" \
  --profile /absolute/profile.json --bars /absolute/bars.csv --config /absolute/resolved.json
```

Use `OfflineDdoResearchProfileV1` in the [research worker](../../../src/experiments/offline_ddo_research_cycle_v1.py).
A profile has the request fields except `learning_evidence_digest`. Set
`schema_version` to `offline_ddo_research_profile.v1` and supply `follow_up_times`
with `meta`, `search` and `measurement` in strictly increasing UTC order after
`times.evaluation`. The worker takes the learning digest and instrument from the
verified export, checks the declared instrument and recomputes the input hashes.
It saves the generated request with the profile digest and follow-up clocks before
measurement. Use a clean checkout and an isolated state root outside the repository.

For an explicitly bound two-trial request, use `--request`:

```bash
./scripts/pt scripts/ops/run_offline_ddo_learning_follow_up_v1.py \
  --root /absolute/offline-state --cycle case-2 export-evidence --plan-digest "$plan_digest"

./scripts/pt scripts/ops/run_offline_ddo_learning_follow_up_v1.py \
  --root /absolute/offline-state --cycle case-2 research --plan-digest "$plan_digest" \
  --request /absolute/request.json --bars /absolute/bars.csv --config /absolute/resolved.json
```

The first command returns the `content_hash` used as `learning_evidence_digest`
in the request. The request schema is
`OfflineDdoResearchRequestV1` in
[offline_ddo_research_cycle_v1.py](../../../src/experiments/offline_ddo_research_cycle_v1.py).

- Bind `instrument_id` to the canonical instrument in the exported outcome.
  Supply the source digests for the declared feature and strategy context.
- Supply finalized, timestamp-indexed bars for that instrument. The index is
  bar-open time, `is_final` is boolean and `bar_interval` declares the duration
  of one bar. `bars_known_at` is the declared UTC availability time of the
  complete dataset. Bind the loaded frame and resolved config with
  `native_research_input_hashes_v1`.
- The resolved strategy configuration supplies the reference parameters. Declare
  the first and next search axes, seed and explicit UTC clocks. The baseline
  search starts after the learning evidence was available and after the dataset
  was known. The next search starts after the first measurement and Meta step.
- Supply the observed gap dimensions and threshold-policy digest for the declared
  offline comparison context. Supply the protected digest baseline for the
  scoped GVEF replay. These are caller declarations and retain their provenance.

The worker persists the request and admission, measures the reference, and
runs up to one candidate per search. The first archived measurement feeds
both Meta and search coverage. Search records distinguish prior measured
coverage, failure dispositions and new proposals. Meta proposals influence
search priority when the canonical Meta policy emits them. The DDO outcome
remains lineage evidence. Native scores come from the supplied backtest data.

When both native measurements exist, GVEF retains both original numeric
packets and evaluates their join in the local self-learning domain. The GVEF
replay reference is the first native result. The backtest comparison
reference remains the measured configuration. The result keeps economic
qualification blocked and carries authority `NONE`.

In profile mode, the worker uses the verdict read from the persisted GVEF
receipt and records its follow-up decision under `follow-up-decisions` by receipt
ID. Mechanism `PASS` runs one further search with `next_axes`, a budget of one,
both archived measurements and the existing Meta and failure-memory policies.
The search can finish without a candidate. `BLOCKED` stops the search.
`INCOMPLETE` records a waiting decision and leaves the run open for a retry with
the same profile. A receipt that fails integrity verification stops the worker.
The follow-up and its measured artifact, when present, are returned under
`follow_up`. The economic verdict remains scoped to the evaluated pair.

Outputs are under the cycle directory inside `offline-ddo-research`. A retry
with identical bindings reads the original baseline, owner records and
receipts. A conflicting request for the same cycle is rejected. If either
search is exhausted, the result retains that disposition. An interrupted
native measurement whose original prepared request is missing stays fenced
by the native research owner.

## Recurring offline research

### Schnittstelle vom Testarchiv ins Offline-Lernen

Der gesonderte Aufruf `--test-archive <Datei>` wählt den Vertrag `ResearchCampaignV1`. Er ist mit `--campaign` unvereinbar. Er läuft offline in einem sauberen Checkout. Die [Betriebsgrenzen](OPERATING_MODE_LEARNING_BOUNDARIES_V1.md#schnittstellen-zwischen-testbetrieb-und-offline-lernen) unterscheiden diesen Eingang vom planmäßigen Einzelimport. Ein Aufruf verarbeitet einen begrenzten Durchlauf und installiert keinen Zeitgeber.

Alle drei Verzeichnisse für Paper und Shadow müssen vorhanden sein. Unbenutzte Eingänge können leer bleiben. Das Lernverzeichnis `state` darf sich mit keinem Quellverzeichnis und keinem Teil des Checkouts überschneiden. Das Profil enthält die tatsächliche `observed_surface` des jeweiligen Falls, also `PAPER_EXCHANGE`, `SHADOW` oder `TESTNET`. Die Auswahl von Daten und Versuchshistorie berücksichtigt diese Herkunft. `offline_test_intake_v1` begrenzt den Zugriff auf eine Herkunft während der Verarbeitung. Auch bei einem Fehler endet diese Zulassung.

Für Testnet sind `testnet_root` und ein exakter `slot` zusammen erforderlich. Der Slot enthält `surface=TESTNET`, `lane_id=LANE_3`, `session_id`, `instrument_id`, `venue_native_id`, `starts_at` und `ends_at` mit Zeitzone. Nur das gebundene Instrument darf in `research_inputs` stehen. Ohne `testnet_source` liest der Import archivierte Erstfills aus `research-first-fills`. Mit `testnet_source=BOUNDED_HOST_ENTRY` prüft er den archivierten Hosteinstieg. Beide benötigen die zugehörige Entscheidung. Sie belegen keinen vollständigen Positionsverlauf.

Für vorhandene I17-Belege gibt es vorgelagerte Offline-Aufrufe. `run_i17_shadow_learning_companion_v1 evaluate --test-archive` nutzt den archivierten O4-Beleg. Bei `run_offline_ddo_learning_follow_up_v1` gehört `--test-archive` zum Unterbefehl `complete-shadow`, `verify-shadow-g2` oder `research` mit `--shadow-handoff-digest`. Diese Optionen verwenden die jeweiligen regulären Pflichtargumente. Sie starten keine Beobachtung. Die Archivfreigabe bleibt auf den zugehörigen Lese- und Lernvorgang begrenzt.

The [campaign command](../../../scripts/ops/run_recurrent_offline_research_v1.py)
performs one bounded tick. The cost grid and research data remain offline.
Each tick discovers finalized Paper archives, completed I17 follow-ups
or entries in the selected Testnet slot. A mixed scan interleaves Paper
and Shadow. Inside the workspace lease the reader records the last source
digest atomically in `archive-cursors`, separately for the mixed scan and
each slot scope. The next tick resumes after that source, wrapping once.
If the source disappeared, scanning starts at the beginning. A waiting,
incomplete or blocked attempt consumes one budget unit and advances the
cursor. A pending retry or a verified completion consumes none. For a stable
set of N sources and a positive budget, each continuously eligible source
gets a turn within N completed ticks, including across process restarts.

An injected clock must include a time zone. Before taking a history snapshot,
assigning logical phase times or computing retry deadlines, the reader converts
the instant to UTC. An archive completion records physical wall time in
`completed_at_utc`. The whole experiment becomes eligible at the later of
that time and its final logical phase. New completions retain this instant in
`available_at_utc` and bind the effective job in `archive_job_digest`. Readers
derive availability from the same fields for older jobs. Equality at the
selection cutoff qualifies. Eligible rows retain their chronological completion
order with the learning digest breaking ties. A future experiment contributes
neither Meta input nor parameter regions to this selection.

Before writing a job, the reader checks the native phase and dataset clocks,
then validates every experiment selected for Meta or same-input coverage.
It checks the original job, any time correction, current completion, request,
baseline, result, measurement archive and applicable evaluation receipts.
A source receipt without its corresponding completion signals a missing record.
The reader compares the frozen rows with the current completions and checks
surface, instrument, strategy, measurement and return times against the
original cutoff. It traverses dependencies iteratively and validates shared
ancestors once per read. Cycles fail closed. Cold readback reconstructs both
the ordered Meta references and the covered parameter regions and compares
them with the stored research request. Ordinary retries retain their input
paths, dataset, configuration, code revision, logical phases and history.

The worker checks the normalized data and configuration digests with the
native runner's validator before writing the immutable job. For a previously
blocked input, restore the correct inner hashes in the descriptor at its
original path. The next eligible tick can retain a separate `input-recovery`
record only if substituting the old hashes reproduces the original descriptor
binding and there is no execution directory or clock recovery. The original
job, raw file bindings, source, phase times, history and late returns remain
fixed. The correction binds the current code generation. Its digest and the
original job are checked again on retry and cold readback.

An older job with a nonzero offset can have been frozen before its first
research phase was rejected. Only the exact old phase sequence with matching
source and dataset and no existing execution directory qualifies for a
correction. The original job stays immutable. The reader reconstructs the
cutoff from the first logical phase minus one microsecond, selects history
and known returns as of that instant, and persists one correction under
`utc-recovery` with the original job digest and current code revision. A
retry reuses that correction. The completion binds its digest and the cold
reader checks both records. Existing valid jobs and completed experiments
keep their original provenance checks. An evaluation bound to a different
source generation remains subject to its own validation.

An earlier UTC job may already have reached the baseline before Meta
rejected a measurement created after its consumption time. Recovery requires
the exact generated phase sequence, matching evidence, input hashes, job,
request, verified baseline and a later measurement identified in the rejected
Meta input. A result, candidate archive, symlink or unexpected file blocks
recovery. The correction retains the original cutoff and removes unavailable
history without adding new predecessors. It binds the original job digest and
the byte hashes of the rejected request and baseline. Under the workspace and
execution leases, the reader moves the old execution directory intact into
`clock-originals` before starting the corrected run. An interrupted retry
reuses the single published correction. Cold readback requires both originals
and the correction. No historical evaluation is upgraded to a new generation.

The campaign file is local JSON. Set absolute canonical paths for `state`,
`paper_runs`, `shadow_runs`, and `shadow_follow_ups`. Set positive
`jobs_per_tick`, `retry_seconds`, and `history_jobs`. Map each canonical
instrument ID in `research_inputs` to a list of descriptors containing
`template`, `bars`, and `config` paths. Each template is an
`offline_research_input.v1` JSON object with `schema_version`,
`instrument_id`, `bars_csv_sha256`, `backtest_json_sha256`, and `profile`.
The profile uses the existing research profile fields. Set
`gap_dimensions` to an empty list and omit phase clocks. The tick supplies
phase clocks and verifies the declared observation surface. New dataset versions have
distinct `bars_known_at` values. Keep previously selected files available
for restart. New jobs use the latest version already available at the tick.
With no eligible dataset, the source waits. The state is outside the repo
and source archives.

```bash
./scripts/pt -m scripts.ops.run_recurrent_offline_research_v1 --test-archive /absolute/campaign.json
```

- Paper uses the sealed original decision, fills and Accounting close. The
  learning horizon is `SIMULATED_POSITION_LIFECYCLE`. The research request
  retains net PnL as a decimal string in the original quote currency.
- Shadow verifies the original I17 archive, O4 archive and saved DDO state.
  The binding retains the Mark log return, start/end and bar count. The
  observation has no fills.
- The native provider measures the declared backtest CSV and config. A
  candidate inherits the learning digest as lineage. Meta reads prior
  measured packets of the same instrument and strategy version after the
  earlier jobs have completed. For an identical input descriptor and
  observation surface, the search counts already measured regions as
  covered, including receipts outside the current Meta window. A new
  dataset gets its own measurements.
- A Paper descriptor may supply `paper_fee_tolerance_bps`. The Reality Gap
  compares the backtest taker fee in bps with the original simulated fees
  divided by total simulated fill notional in the same quote currency.
  The comparison measures model parity. Without a comparable observation
  the gap step is `INCOMPLETE`.
- GVEF compares the two new native packets when both exist. Its mechanical
  verdict determines the bounded follow-up. Economic qualification and
  trading authority retain their existing owners. The campaign consumes
  saved observations and research datasets.

The saved Paper and I17 observations precede the new parameter candidate.
A candidate-specific Reality Gap requires a separate, later observation of
that candidate under a comparable measurement contract. The campaign records
exploratory feedback and leaves that comparative evidence open.

## Prospective candidate replay

The [candidate replay command](../../../scripts/ops/run_research_candidate_shadow_v1.py)
freezes both original numeric packets from a passing GVEF mechanism receipt.
It checks the strategy version, effective parameter values, original data
digest and resolved configuration of both packets before registering a
future UTC window. The first packet is the GVEF reference. The second is the
candidate under observation for this experiment. The later follow-up experiment
has its own identity. Registration and replay both require the complete
research chain, including prior experiments used in the search. New plans
bind the absolute campaign directory and completion digest. The pair must
already be available when registered, including its logical measurement time.
The first scored hour must start strictly later. A legacy plan without that
binding cannot serve as a newly verified prospective replay.

```bash
./scripts/pt scripts/ops/run_research_candidate_shadow_v1.py --state /absolute/forward-state prepare \
  --campaign-state /absolute/campaign-state --learning-digest "$learning_digest" \
  --config /absolute/resolved.json --instrument-binding /absolute/instrument-binding.json \
  --start-utc "$window_start_utc" --hours 2
./scripts/pt scripts/ops/run_research_candidate_shadow_v1.py --state /absolute/forward-state observe
./scripts/pt scripts/ops/run_research_candidate_shadow_v1.py --state /absolute/forward-state verify
```

After the registered window closes, `observe` requests original finalized
hourly Last, Mark and Index candles and settled funding-rate history from
public OKX EEA endpoints. The original response bytes, endpoint, query and
receipt time are retained. Both profiles consume the same complete window.
For MA crossover v1, the common pre-window history through the boundary
close includes the larger of the volatility lookback and both slow windows,
plus one close for the preceding comparison. Unsupported warmup rules fail
before registration. Each additional 100-hour page is bound to an explicit
exclusive cursor for Last, Mark and Index and retained for offline readback.
Both replays initialize their simulated state before the scored interval.
The funding history must cover the entire input window. The score starts from the simulated equity
at the window boundary and uses candle-close timestamps. The funding series is
a market context input dated by the funding event. The replay result reports
engine equity before verified funding cashflows, with the execution cost model
from the original experiment, including the engine's closing convention.

This is a forward replay on newly captured market inputs. It records the actual
parameters consumed by the replay, the Master V2 engine signals and the
simulated equity series. The observations needed for an I17 candidate-specific
Reality Gap include which configuration the I17 decision producer actually used
and an independent measurement of the same metric. The replay receipt carries
`reality_gap_status=INCOMPLETE`, `economic_qualification_status=BLOCKED`, and
authority `NONE`. It has no promotion or apply consumer.

### Draft for an economic comparison

The [original self-learning master](../evidence/self_learning_original_layers_restoration_v1_2026_11_04/originals/self_learning_master_core_bound.original.txt)
specifies the sequence from candidate to Shadow evidence, Reality Gap,
research memory and the next hypothesis. GVEF binds the evidence for an
evaluation. The economic judgement needs a versioned owner policy.

The proposed primary metric is net return on beginning equity, measured for both
profiles over the same independent observation horizon. Use fees and slippage
from the measurement's accounting basis and reconcile funding against applied
position quantities and event times. Count each cost once. Specify the position
state at both boundaries, the settlement and price basis, and the unit. Pair the
candidate and reference observations by window and use the difference in returns.
Keep drawdown, sample sizes and an
uncertainty estimate with that difference. A two-hour observation can test the
data flow. The responsible owner must ratify the evaluation horizon, required
sample size, uncertainty method and pass thresholds before a quality claim.
Incomplete or incomparable evidence leaves the verdict `BLOCKED`.

### November 15 candidate comparison evidence

Both archives bind MA 10/30 and MA 10/40 to the same OKX ETH-X-PERP
instrument and USD settlement. The forward replay window was 00:00–02:00
CET. Both profiles produced two neutral hourly engine signals and a 0.00%
modelled equity return before verified funding cashflows. The replay result
body digest is
`5aef5b589331e97ff237cc44b051eb16bfc743f417120248a4c97fd69ab4ff90`.
The recorded funding rates describe market events. An applied cashflow also
requires the position quantity and accounting entry at the event.

The 17:01–19:01 CET I17 Shadow observed 3,007 distinct Mark events.
The two profiles differed in 1,496 raw MA outputs. Both profiles recorded
the same intended action, `NONE`, throughout the window. The paired
bridge ledger SHA-256 is
`231ddecb043b6ae1b8cf15c6e90d544c036e63ef59888520a05f692274579e15`.
The paired analytical equity was constant and the sealed fill ledger was
empty. The I17 reconstruction verifier reconciled the session at zero
fills. The session verdict retained `economic_validity_pass=false`.

SL05 requires comparable economics, including the horizon, model and risk
bindings. SL07 compares an expected and observed measurement of the same
profile. A difference between the two profiles on one surface alone
answers the separate candidate comparison question. This evidence leaves
the economic comparison blocked and the Reality Gap incomplete. A
decision-bound chain through position state, simulated execution and
accounting per profile is still required to measure the proposed return.
The [SL07 consumer](../../../src/experiments/canonical_reality_gap_store_v1.py)
also requires a versioned metric, unit, threshold policy and evidence references.

## Historical I17 candidate comparison

The [I17 comparison command](../../../scripts/ops/run_i17_candidate_comparison_v1.py)
revalidates the frozen GVEF pair and the original sealed I17 decision and
market ledgers. It runs the existing I17 observation bridge twice, starting
each profile in its own local state. The strategy registry in both runs
contains the same canonical `ma_crossover` entry. Both runs use the same
recorded Mark observations, original decision times and I17 safety inputs.
The market observation acceptor evaluates the archived venue event time and
Mark for the same instrument in both arms. A repeated event with a new receive
time does not advance the market observation epoch. The direction confirmation
owner consumes this accepted observation through the integrated replay and
retains its own Long and Short progress separately for each profile.

```bash
./scripts/pt scripts/ops/run_i17_candidate_comparison_v1.py \
  --state /absolute/i17-comparison --pair-plan /absolute/forward-state/plan.json \
  --campaign-state /absolute/campaign-state --base-config /absolute/resolved.json \
  --i17-evidence /absolute/qualified-i17/evidence --capture-public-last
```

The optional capture performs one public OKX EEA request for finalized hourly
Last candles and retains the original response and capture times. Replace
`--capture-public-last` with `--verify` to recompute the result from the saved
inputs. For each cycle, the MA uses only candles that had closed by the
original decision time. The hourly candle index and I17 decision epoch are
different coordinates. The receipt records both, the market observation
epoch and classification, directional confirmation progress, and the strategy
parameter and signal digests. It records the actual Suitability output when
that owner is reached, the decision reasons and the Double Play outcome. The bridge reads the same existing governed parameter
seam for both arms. The comparison carries authority `NONE`.

The hourly Last data was retrieved retrospectively. This fixture shows
historical decision behavior under the specified profiles. A prospective
I17 observation requires the profiles and candle availability to be bound
before the decisions under study, followed by independent, comparable
measurements for any Reality Gap.

### I17 decision-time input preflight

The same command accepts `--decision-time-last-captures` in place of
`--capture-public-last`. Supply a separate sealed JSON archive with schema
`i17_decision_time_last_captures.v1`, the frozen `plan_digest`, the
`original_i17_manifest_sha256` and an ordered `captures` array. Each entry
keeps the request, raw response, response hash, and request and receipt times
in the Last-candle archive format. Use captures that extend a contiguous
prefix of finalized Last hours. Earlier warmup bars must agree where they
overlap.

Both profiles and their research input must be known at preregistration
before the window opens. The I17 mark archive must lie inside that window.
Each decision uses the latest finalized hour from the captures received by
its own decision time. While a just-closed candle is in transit, both arms
continue with the previous available hour. The preflight stops if the first
decision has no available warmup. Each cycle records the selected close time,
receipt time and capture digest along with the consumed strategy material.
`--verify` replays the same inputs and checks the stored result.

The Last-candle capture entry point is `capture_decision_time_last_v1`.
It takes an isolated archive, the frozen plan, the intended I17
preregistration scope digest, an explicit transport and a UTC clock. It
stamps the request and receipt around the transport call, validates the
finalized OHLCV and stores one immutable response per hour. A repeated
request for that hour reads the saved response. Each request is limited to
100 bars. The host primes overlapping pages before the first Mark when
needed. The joined prefix available at the first decision must include
at least one more close than the longer slow window. This supplies both
averages needed to detect a crossing. For a registered warmup, the first
eligible candle opens at `warmup_start_utc`. The close at that timestamp
belongs to the preceding candle and cannot initialize the target.
Host, replay and preflight require the complete registered prefix through
the selected close, including the close at the scheduled start. They keep
all later crossings in that prefix. Older plans without a registered
warmup retain the minimum history check. A short prefix blocks comparison
and sealing. A later receipt cannot repair an earlier decision. Historical
replay may load additional pages and binds all of them to the result.
`seal_decision_time_last_v1` checks the original I17 manifest and the scope
bound by its preregistration, then writes the archive consumed by
`--decision-time-last-captures`. The comparison verifies the scope again.

This mode reads archived evidence offline and emits
`I17_DECISION_TIME_OFFLINE_PREFLIGHT` with authority `NONE`.

### I17 host comparison

An I17 host can receive an explicit `I17CandidateHostObservationV1` bound to
the frozen plan and its local Last-capture journal. The preregistration's
strategy components must carry the plan digest produced by
`candidate_plan_component_v1`. The existing preregistration scope digest binds
that identity before authorization consumption. A mismatched plan or a
candidate preregistration without its observer stops at preflight.

The observer consumes the host's Mark event and natural receipt time. It
reads the scoped journal and stamps its own paired decision cutoff. Both
profiles then use the latest available finalized Last prefix. The canonical
market observation acceptor handles event identity, and each arm retains its
own direction confirmation and simulation state. The MA value enters
Suitability. The receipt records that owner's actual response when reached
and the subsequent Double Play outcome. Each paired receipt in the bridge
cycle ledger references the original host decision, the original Mark clocks
and the Last close and receipt clocks.

The host also retains `simulated_economics` per profile in the sealed bridge
cycle ledger. This carries the arm's original cycle, decision, risk and
intent identities, the simulated fill where present, and the resulting
position and accounting state. The portfolio hashes identify the pre-cycle
and post-cycle states. The model digest and parameters identify the modelled
fees, slippage and funding. These values belong to the analytical simulation.
Venue funding cashflows and SL07 comparability still require their own
evidence. The historical comparison receipt keeps its existing format.

The [productive observation CLI](../../../scripts/ops/run_integrated_paper_shadow_productive_authorization_issuance_and_real_network_v1.py)
accepts the same sealed `--candidate-plan` at token issuance, preregistration
and run. Set `--earliest-start-unix` explicitly and keep the planned session
inside the frozen plan window. The run also takes a separate
`--candidate-journal` directory. The existing session-bound operator GO and
authorization consumption gate apply before the transport opens.

The candidate session admits only the additional public OKX EEA GET for
ETH-X-PERP Last candles with a UTC-aligned one-hour cutoff. The first poll
loads the previous completed hour before requesting the Mark price. Later
polls capture the newly closed hour and retain the earlier available prefix
while a new candle is unavailable. A failed candle-data validation pauses
capture retries for 15 seconds. The transport's authorization, network and
rate-limit boundaries apply to this request.

Missing initial Last evidence marks the candidate comparison failed for that
session. The ordinary Shadow observation continues through its owners when
the Last data is missing. The comparison carries authority `NONE`.
Economic qualification also requires a comparable measurement.

### Offline readback of simulated I17 accounting

Use the same original GVEF plan, campaign and resolved config with a completed
I17 candidate observation archived with per-profile `simulated_economics`.

```bash
./scripts/pt scripts/ops/run_i17_candidate_comparison_v1.py --host-economics \
  --state /absolute/i17-accounting --pair-plan /absolute/forward-state/plan.json \
  --campaign-state /absolute/campaign-state --base-config /absolute/resolved.json \
  --i17-evidence /absolute/qualified-i17/evidence
```

The readback checks the sealed host archive, the preregistered profile plan
and the original Mark and decision clocks. It applies the archived intents
to the existing isolated analytical portfolio model for each profile. The
calculated fills, fees, slippage and per-cycle portfolio states must match the
sealed records. The resulting `host-economics.json` binds the archive, plan,
model, code revisions and decision window to the reconstructed states. Add
`--verify` to rebuild the result and compare it with the saved receipt.
Archives without the per-profile records fail before a receipt is written.

The receipt carries the analytical portfolio's accounting units and modelled
funding. Its prices and position state support archival reconstruction.
The analytical portfolio multiplies quantity by price without the venue
contract size and debits purchase notional from cash. Its equity is an
analytical trace.

Add `--paper-terms-evidence` with the path of the sealed Paper archive to rebook
the same archived actions with the existing futures fill builder and accounting owner.
The original Paper profile supplies the explicit contract and margin terms.
Its instrument, contract size, lot, tick, settlement currency and leverage
must agree with the instrument metadata bound to the GVEF plan. Candidate
cycles retain the original typed order intent when it exists. Opening fills
require that intent's native contract quantity. A position-derived exit can
reduce the verified position according to the futures owner's size and side
checks. Missing opening quantity provenance prevents a futures receipt.
The separate `host-futures-accounting.json` records the source manifest and
contract digests and the resulting futures portfolios in settlement currency.
The archived decision sequence itself stays fixed during this rebooking.

Add `--funding-evidence` with the original `public-input.json` for the same
frozen plan to also book funding in that replay. The reader checks the
original endpoint, query, response hashes and post-window capture times. The
history page must reach the window start and supplies the timestamps and
realized rates. Settlement frequency follows the archived events. The
simulated price basis is the finalized hourly OKX Mark candle whose close
coincides with the funding timestamp.

Each archived settlement from the first through the last observed decision
uses the native contracts held immediately before it. A fill with the same
timestamp follows the funding event in the simulation. The existing futures
accounting owner posts the signed amount once per instrument and event. The
separate `host-futures-funding.json` retains the realized rate, price basis,
position side and size, applied fill references and source and knowledge
times. An incomplete history or missing finalized settlement Mark stops
before the funded receipt is published. Rates acquired after the window
are used only for this later rebooking.

The funded receipt leaves the economic qualification blocked and the Reality
Gap incomplete. The booking uses the specified simulation basis. SL07 still
requires a comparable expected measurement and a versioned threshold policy.
See the [OKX funding history API](https://www.okx.com/docs-v5/en/#public-data-rest-api-get-funding-rate-history),
the [linear contract funding basis](https://www.okx.com/en-eu/help/funding-fee-mechanism-eea)
and the [adjustable settlement schedule](https://www.okx.com/en-eu/help/perps-funding-fee-mechanism).

### Backtest valuation on the I17 accounting basis

Use `--backtest-economics` with the sealed decision-time Last archive,
Paper terms and the frozen plan's public funding evidence.

```bash
./scripts/pt scripts/ops/run_i17_candidate_comparison_v1.py --backtest-economics \
  --state /absolute/i17-backtest --pair-plan /absolute/forward-state/plan.json \
  --campaign-state /absolute/campaign-state --base-config /absolute/resolved.json \
  --i17-evidence /absolute/verified-market-tape/evidence \
  --decision-time-last-captures /absolute/scoped-last/captures.json \
  --paper-terms-evidence /absolute/sealed-paper-archive \
  --funding-evidence /absolute/forward-state/public-input.json
```

The sealed I17 archive verifies market events and their original decision
clocks. The backtest recomputes the two decisions on those market inputs
with separate replay states. Each decision uses the latest finalized Last
prefix available at its cutoff. Observed actions and fills do not feed
the replay. The same futures-accounting owner used for host readback
handles the replayed fills and settled funding.

Both receipts include net change in equity divided by beginning equity,
a flat opening state, terminal Mark valuation of any open positions,
and model, decision-configuration and governed-seam digests. The backtest
receipt also binds its tape and scoped Last archive. It writes
`backtest-futures-funding.json` and supports deterministic `--verify`.
This is a window-specific expected value. SL07 still needs the independent
observation, admission of matching measurement conditions and the
versioned threshold policy before producing a Reality Gap record.

### Prepare comparable I17 measurements for SL07

Freeze the funded backtest receipt before registering the later Shadow plan.
Pass the versioned policy JSON as `--reality-gap-policy` to the existing
`prepare` command. The plan stores its digest, and the I17 preregistration
scope already binds the plan digest. Use a new forward-state directory for
the later window.

The `i17_reality_gap_policy.v1` JSON includes `schema_version`,
`registered_at_utc`, `expected_plan_digest`, and `expected_receipt_digest`.
Use the `sha256` fields of the original plan and backtest receipt envelopes.
Declare the UTC bounds with `expected_window_start_utc`,
`expected_window_end_utc`, `observed_window_start_utc`, and
`observed_window_end_utc`. Declare `minimum_cycles`,
`minimum_fills_per_profile`, `max_boundary_skew_seconds`, and
`max_abs_net_return_gap`. The windows must have equal planned duration.
The threshold is an absolute difference in net-return fractions, so a
fraction of 0.01 represents one percentage point.

After the later Shadow has its own funded host readback, prepare the dimensions.

```bash
./scripts/pt scripts/ops/run_i17_candidate_comparison_v1.py reality-gap \
  --state /absolute/i17-gap-inputs \
  --expected-plan /absolute/backtest-plan/plan.json \
  --pair-plan /absolute/later-shadow-plan/plan.json \
  --expected /absolute/i17-backtest/backtest-futures-funding.json \
  --observed /absolute/i17-shadow/host-futures-funding.json \
  --policy /absolute/reality-gap-policy.json
```

The reader verifies the precommitment, distinct observation sources,
actual coverage, sample bounds, and matching profile, model, contract,
currency and valuation semantics. It checks the equity arithmetic and
emits one typed `pnl` ratio dimension per profile in
`i17-reality-gap-inputs.json`, with policy and source digests. Run the same
command with `--verify` for deterministic readback.

A durable record still belongs to the
[canonical SL07 store](CANONICAL_REALITY_GAP_STORE_V1.md) and requires an
exactly bound complete experiment record. The next research iteration may
consume a gap after that owner records it under a compatible identity.

### Rückgabe einer späteren gepaarten Messung

Eine neue Forward-Präregistrierung mit Reality-Gap-Policy bindet ihre Ursprungskampagne. Der reguläre I17-Schritt `reality-gap` publiziert nach erfolgreicher Dimensionsprüfung je Profil den SL07-Record. Bei historischen Plänen kann der Aufruf das Ziel mit `--campaign-state` angeben. Beide Pläne müssen mit dem geprüften Forschungspaar und seinen Kenntniszeiten übereinstimmen. Bei gebundenem oder angegebenem Ziel prüft der Aufruf diese Zuordnung vor der ersten unveränderlichen Ablage der Dimensionen. Ein abgelehnter Plan lässt das Ausgabeverzeichnis für eine Korrektur frei. Ein Schreibaufruf ohne Ziel wird abgewiesen. Das Kampagnenarchiv liegt getrennt von Messbelegen und Zwischenablage. Nur die Rückgabe öffnet den Offline-Kontext für Shadow. `--verify` prüft mit Ziel auch die gespeicherten Originale, beide SL07-Einträge und den gemeinsamen Abschluss. Ohne Ziel prüft es nur die Dimensionen. Paket, vollständiges Experiment, Parameter, Policy und Wissenszeit identifizieren den Vergleich. Eine Schwellenüberschreitung erzeugt einen gebundenen Failure-Memory-Record. Erst wenn beide Profile vollständig gespeichert sind, wird die Übergabe sichtbar.

Plan und beobachtete Marktsequenz identifizieren ein I17-Messpaar innerhalb der Kampagne. Die erste Originalquittung bleibt gebunden. Bei abweichender Dezimalschreibweise von Anfangswert, Endwert oder Nettorendite belegt `observed_measurement_digest` die wertgleiche Darstellung, sofern ihr Digest vom Original abweicht. Ein gleichwertiger Wiederholungsversuch verwendet die erste Ablage einschließlich ihrer Uhrzeiten. Widersprüche zum selben Paar sperren die Rückgabe. Eine andere Marktsequenz bleibt eigenständig. Mehrfach vorhandene Paare werden bei der Auswahl und beim Lesen gesperrt. Es erfolgt keine automatische Umschreibung alter Belege.

Der Vergleich prüft vor der Ablage, ob die Umwandlung der Nettorenditen und der Grenze in das Zahlenformat von SL07 das Urteil ändern würde. Bei einem Wechsel zwischen zulässig und überschritten stoppt die Übergabe. Die exakte Grenze selbst ist zulässig.

Der erste Eingang (`received`) bindet die Messungen und bleibt bei Wiederholung erhalten. Erst nach dem Rücklesen beider Profile und ihrer gegebenenfalls nötigen Fehlereinträge erhält der gemeinsame Abschluss in `ready.json` die Zeit `available_at_utc`. Neue Auswahlen nutzen die Übergabe frühestens zu diesem Zeitpunkt. Ein Abbruch davor verschiebt die Verfügbarkeit auf den erfolgreichen Wiederanlauf. Das erneute Lesen eines Auftrags prüft dieselbe Zeitgrenze. Bei alten Abschlüssen ohne belegten Abschlusszeitpunkt bleibt die Verfügbarkeit unbekannt. Solche Einträge werden für neue Auswahlen ausgelassen. Bereits eingefrorene Schlüssel bleiben unter der bisherigen Eingangsprüfung lesbar, soweit die übrigen Bindungen stimmen.

Der nächste Forschungsjob friert die verfügbaren Übergaben für seine ausgewählte Experimenthistorie ein. Meta erhält die Originalmessungen und spätere Gap- und Fehlereinträge. Kostenbefunde verwenden die typisierte Kostendimension und ihre Modellidentität. Ein PnL-Gap allein erlaubt keine Attribution an Gebühren. Parameter- und Hypothesenvorschläge werden am Suchkandidaten gebunden. Ein Modelluntersuchungsauftrag trägt den Zielmodelldigest und kann mit dem passenden F2-Szenarioarchiv untersucht werden. Die tatsächliche Auswahl und ihre Messung bleiben am Such- und Ausführungsrecord nachlesbar. Bei einem ausgeschöpften Suchraum bleibt das Ergebnis erschöpft.

Bei einem Meta-Vorschlag zur Kostenuntersuchung speichert der Worker die nächste Forschungshypothese unter `cost-hypotheses` mit Vorschlag, Meta-Identität, Instrument und Lernquelle. Die optionale Kampagnenzuordnung `cost_grids` führt vom Zielmodelldigest zum F2-Archiv (`archive`) und zu dessen `execution_digest`. Sobald ein passendes Archiv vorliegt, berechnet der bestehende F2-Consumer beim Kampagnentick das OOS-Szenarioergebnis. Bis dahin bleibt der gebundene Untersuchungsauftrag offen.

### Rückführung eines nachfolgenden 400-Minuten-Fensters

Für den ETH-USDT-SWAP-Versuch bindet GVEF den ersten tatsächlich gemessenen Vorschlag aus der Dreitagesauswahl (MA 10/95), den ersten Vorschlag aus der Einzeltagesauswahl (MA 10/75) und die gemeinsame ursprüngliche Referenz (MA 10/100). Die beiden Auswahlversuche müssen bis auf ihren früheren Wirtschaftsbeleg dieselben gebundenen Eingaben besitzen. Die Referenz stammt aus ihrer Baseline-Messung. Beide Differenzen sind in USDT als 10/95 minus Vergleichsvariante definiert. Ein wirtschaftliches Ergebnis gehört zu einem einzelnen, späteren Fenster mit modellierter Ausführung.

`./scripts/pt -m scripts.ops.independent_learning_window_v1 --sources quellen.json` erstellt nach Abschluss den Beleg in `gvef-window` im Studienverzeichnis. Das Quellenobjekt enthält die absoluten Lernzustandsverzeichnisse `panel_state` und `single_state`, den gemeinsamen `cycle`, das absolute Studienverzeichnis `study`, den relativen Namen `market_directory` des vollständigen Rohdatenarchivs und `plan_sha256` über die unveränderten Bytes von `versuchsplan.json`. Die Prüfung reproduziert `ergebnis.json` aus 400 finalen Last- und Mark-Minuten sowie dem realisierten Funding. Sie bindet die originalen Auswahldaten, das Marktmanifest, die gemeinsame Kostenrechnung, den Start flat und den kostenpflichtigen Schluss am Fensterende. Der erste erfolgreiche Nachweis legt die Kenntniszeit fest. Die Beleg-ID steht in der Datei `receipt.json` im Verzeichnis `gvef-window`.

Eine Folgekampagne kann diese Quellen als `prior_window` mit `meta_at` angeben. Ohne `window_receipt_id` erhält Meta nur die beiden gemessenen Auswahlversuche. Mit der zusätzlichen ID wird der Fensterbeleg erneut geprüft. Die Meta-Entscheidung muss ab Kenntnis des Belegs liegen und der neue Messdatensatz zeitlich auf das Fenster folgen. Der bestehende Tagespfad bleibt separat.

Die Vergleichbarkeit und Forschungsautorität folgen §§ 10, 11 und 16 des Learning Master Runbooks. Die konkrete Wiederholungsregel gehört zu diesem Fenstertyp. Liegt eine der zwei Auswahlen nach Kosten strikt vor der anderen und vor MA 10/100, erhält ihre Parameterregion einen Vorschlag für eine unabhängige Wiederholung. Bei Gleichstand an der Spitze oder fehlendem Referenzvorteil entsteht kein Zusatzvorschlag. Ein relativer Vorteil kann auch bei absolutem Verlust vorliegen. Der Vorschlag ist ausschließlich eine Forschungspriorität. Aus einem Fenster folgen weder verallgemeinerte Rangfolge noch produktive Freigabe.
