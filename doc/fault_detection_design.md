# Edge fault detection and fix recommendations

Status: design proposal, not started. Date: 2026-12-13.

## 1. Summary

**Goal.** Sunalyzer should detect inverter problems and recommend fixes that
fit the specific inverter model, running entirely on the edge device (the
Raspberry Pi, NAS or laptop that already runs Sunalyzer). No cloud.

**Decision.** There is no ready-made trained model that does this for the
inverter brands Sunalyzer supports (Deye/Sunsynk, Solis, Huawei, Sungrow,
Growatt, GoodWe, Fronius). Instead the engine has three layers:

1. **Fault codes + fix library** (no machine learning): read each inverter's
   own fault and alarm registers, normalise them, and look up meaning,
   severity, likely causes and recommended fixes in a library keyed by brand
   and model family. This is the core and is built first.
2. **Per-site anomaly detection**: small statistical / ML models trained on
   the device, on that site's own Sunalyzer history, to catch problems the
   inverter does not flag (underperforming strings, battery degradation,
   wiring and communication issues).
3. **Optional local language model**: a ~1-2B parameter model that rewrites
   the decisions of layers 1 and 2 into a plain-language explanation. It
   never decides on its own what is wrong or what to do.

The first deliverable is layer 1 for the three-phase Deye hybrid we can test
on real hardware.

## 2. Background: what exists today

### Pretrained models and datasets

| What | Examples | Why it does not fit |
| --- | --- | --- |
| Research models on lab data | CNN, CNN-BiLSTM, XGBoost and variational-autoencoder classifiers trained on the GPVS-Faults dataset; reported accuracy roughly 87 % (XGBoost) to 99 % (VAE) | Trained on high-rate PV array current/voltage from one lab rig with injected faults. A residential inverter read over Modbus every 5 s exposes different, much coarser signals, so these models do not transfer. Weights are mostly not published. |
| Panel image models | YOLO-based thermal / drone image fault detectors | Need thermal or drone images; Sunalyzer has none. |
| Demos | Hugging Face Space "PV Fault Detector" | A demo on synthetic inputs, not a deployable inverter model. |

The GPVS-Faults dataset (CC BY 4.0) is still useful for offline research
into layer 2 techniques, but not as a source of deployable weights.

### What the inverters already provide

Every supported inverter diagnoses itself and exposes fault or alarm codes
locally. This is the most reliable signal available and needs no training.

| Brand | Where faults are exposed | Known caveats |
| --- | --- | --- |
| Deye / Sunsynk / Sol-Ark | Alarm, warning and fault information words in the Deye Modbus protocol; bits map to F-codes (e.g. F01 DC polarity reversed, F07 DC start failure, F13 work/grid mode changed, F58 BMS communication) | F-numbers and meanings vary by model, firmware and rebrand. Exact registers must be confirmed from the protocol PDF for single- and three-phase. |
| Huawei SUN2000 | Alarm bitfields in holding registers 32008-32010; fault code 32090; device status 32089 | Bit meanings differ between third-party sources; use Huawei's official interface definition per model. |
| Sungrow | Work state (5038) and fault/alarm code (5045) on string inverters, valid only in fault/alarm state; SH hybrids use a fault block around 13000+ | Documented addresses are one higher than wire addresses; SH register set differs from SG. |
| Growatt | Fault/warning code at input register 105 on some models; SPH-TL3 reports faults in input registers 1001-1008 | Users report 105 staying 0 on some models, and codes not matching the manual table. |
| GoodWe | Error codes and work mode through the `goodwe` library | Not yet researched in detail. |
| Solis | Fault code registers in the Solis RS485 protocol | Not yet researched. |
| Fronius | Status and error codes in the Solar API | Not yet researched. |

## 3. Architecture

```
            inverter (Modbus / Solarman / Solar API)
                          |
                    device driver
        (power, energy, battery  +  fault/alarm words)
                          |
         +----------------+----------------+
         |                                 |
   Layer 1: fault decoder            Sunalyzer database
   brand/model register map          (per-minute history)
   -> normalised fault events              |
         |                          Layer 2: anomaly models
         |                          trained on this site
         |                          -> anomaly events
         +----------------+----------------+
                          |
                 recommendation engine
       fix library (brand / model family / code)
       + anomaly rules  -> recommendations
                          |
        (optional) Layer 3: local small LLM
        rewrites the chosen library entries
                          |
               API  ->  dashboard / history
```

Everything runs inside the existing grabber/server processes, or as a third
lightweight process started by `run-local.sh` / supervisord. Nothing writes
to the inverter.

## 4. Layer 1: fault codes and fix library

### Reading faults

* Each driver gets a `read_faults(transport)` method returning the raw fault
  and alarm words (and a running-state value where the brand has one).
* A per-brand **decoder** turns raw words into **normalised fault events**:

  ```
  FaultEvent:
    brand, model_family     e.g. "deye", "three_phase_lv"
    vendor_code             e.g. "F07", "2001", "428"
    category                dc_input | ac_grid | battery | bms_comms |
                            insulation | temperature | internal |
                            communication | configuration | informational
    severity                info | warning | fault
    first_seen, last_seen, active
  ```

* Polling: fault words are read with the normal reading cycle (5 s). Only
  changes are stored (raised / cleared), so the history stays small.

### Fix library

A plain data library in the repository (YAML or JSON), one file per brand,
keyed by model family and vendor code:

```yaml
# backend/diagnostics/library/deye.yml
model_families: [single_phase, three_phase_lv, three_phase_hv]
codes:
  F07:
    title: DC start failure
    category: dc_input
    severity: fault
    meaning: The DC bus voltage could not be built from PV or battery.
    likely_causes:
      - PV and battery both too low to start (night, deep discharge)
      - Battery breaker off or BMS cut-off
    recommended_actions:
      - action: Check that the battery breaker is on and the battery is not in protection.
        who: owner
      - action: Restart the inverter (AC off, DC off, wait 1 minute, DC on, AC on).
        who: owner
      - action: If it persists, contact the installer for a DC bus inspection.
        who: qualified_electrician
    applies_to: [single_phase, three_phase_lv, three_phase_hv]
    firmware_notes: Numbering differs on some older firmware.
    source: Deye hybrid user manual, error code table (paraphrased)
```

* Entries are written in our own words from vendor manuals (do not copy
  manual text verbatim) and cite the manual they came from.
* Every action is tagged with who may do it: `owner`, `installer` or
  `qualified_electrician`.
* Model-specific overrides: a code can have different text per model family
  or firmware range.
* Unknown codes still produce an event ("Unknown fault F99 on Deye three-phase
  LV") with a generic recommendation to check the inverter display and
  contact the installer.

### Recommendation rules on top of codes

Some fixes depend on context the code alone does not give. Simple rules
combine a fault with current data, for example:

* F58 (BMS communication) **and** battery SoC stuck for 30 min -> check the
  BMS cable and battery protocol setting.
* Grid over-voltage alarms that only occur when export is high -> ask the
  installer about grid impedance / export limiting.
* Repeated F13 after work-mode changes -> informational, no action.

## 5. Layer 2: per-site anomaly detection

Detects problems the inverter does not report. Models are trained on the
edge device from the site's own history, so no pretrained weights are
needed and every installation calibrates itself.

| Check | Method | Data it needs |
| --- | --- | --- |
| PV underperformance (soiling, shading, failing string, MPPT issue) | Expected-production baseline per time of day and season (quantile regression or rolling percentiles of the site's best days); flag sustained ratio drops. Per-MPPT ratios where the driver reads PV1..PV4 separately. | Per-minute PV power, per-MPPT power |
| String imbalance | Compare MPPT inputs against each other at the same time; flag persistent divergence. | PV1..PV4 power |
| Battery degradation | Trend of discharged/charged ratio and of usable energy between SoC levels. | Battery energy counters, SoC |
| Abnormal SoC behaviour | Isolation forest or robust z-score on SoC change vs battery power. | SoC, battery power |
| Wiring / CT clamp problems | Rules: negative load, grid import while exporting, load > PV + grid + battery. | Live power values |
| Communication problems | Rule: gaps in readings, dongle timeouts per hour. | Grabber log / reading timestamps |
| Clipping and export limiting | Flat-topped production at a constant level on sunny days. | Per-minute PV and feed-in |

Implementation notes:

* scikit-learn (Isolation Forest, quantile models) and NumPy are enough; both
  run on a Raspberry Pi. Models are retrained nightly on the last 30-90 days
  and stored next to the database.
* Anomalies become events like faults (`source: anomaly`) and map to
  recommendations through the same library (generic entries such as
  `ANOMALY_PV_UNDERPERFORMANCE`).
* No weather data is used initially (offline design). An optional local
  irradiance sensor or a weather import can improve the baseline later.
* GPVS-Faults can be used to experiment offline with features and
  thresholds, but the deployed models are trained per site.

## 6. Layer 3: optional local language model

* Purpose: turn a fault event plus its library entry into a short,
  plain-language explanation in the user's language.
* Model size: about 1-2B parameters, 4-bit quantised (e.g. Qwen 1.5B class or
  Gemma E2B class), via llama.cpp. Reported speeds on a Raspberry Pi 5 are
  roughly 9-12 tokens per second for generation, slower with long prompts;
  a 150-token explanation takes around 15-30 s, so it runs in the background.
* The model only rephrases the library entry it is given (retrieval from the
  library). It never chooses the fault or the fix. If it is disabled or too
  slow, the library text is shown directly.
* Off by default; enabled with a config setting on capable hardware.

## 7. Safety rules

* Sunalyzer only **reads** from the inverter. No recommendation is ever
  applied automatically, and no settings are written.
* Any action involving opening the enclosure, DC wiring, battery terminals
  or grid connection is marked **qualified electrician only**.
* Severity `fault` with categories `insulation`, `dc_input` (arc fault),
  `battery` (over-temperature) shows a prominent warning to isolate the
  system according to the manual and call an electrician.
* The UI always shows the vendor code and the manual reference so the
  user or installer can check the original documentation.

## 8. Integration with Sunalyzer

* **Drivers**: `read_faults()` per brand; fault registers listed in the
  probe tool output for hardware verification.
* **Database**: new tables, following the pattern of the battery tables
  (existing tables untouched):
  * `fault_events` (id, brand, model_family, vendor_code, category,
    severity, source [inverter|anomaly], first_seen, last_seen, active)
  * `anomaly_models` metadata (trained_at, data range, parameters)
* **API**: `query?type=faults` (active + recent events with
  recommendations), included in `query?type=current` as an active-fault
  count.
* **Dashboard**: a "Health" card (OK / warnings / faults) and a fault badge
  on the inverter icon in the power-flow diagram; a "Diagnostics" page with
  active faults, history and recommendations.
* **Config**: `diagnostics: enabled`, `anomaly_detection: enabled`,
  `explanations_llm: off | path to model`.
* **Languages**: library text in EN first; DE and FR follow the existing
  localisation approach.

## 9. Rollout plan and open questions

| Phase | Scope | Verifiable on |
| --- | --- | --- |
| 1 | Deye three-phase LV: read fault words, Deye F-code library, Health card, diagnostics page | Our Deye SG04LP3-class hybrid |
| 2 | Deye single-phase / HV, Huawei, Sungrow, Growatt, GoodWe, Solis, Fronius decoders and libraries | Needs testers with that hardware |
| 3 | Layer 2 anomaly checks (PV baseline, battery trend, wiring/communication rules) | Our Deye after a few weeks of history |
| 4 | Optional local LLM explanations | Raspberry Pi 5 / laptop |

Open questions and risks:

* **Register verification**: fault register addresses and bit meanings
  conflict between sources for several brands (see section 2). Each brand
  needs checking against the official protocol and real hardware.
* **Firmware differences**: Deye F-numbers and Growatt codes vary by
  firmware; the library needs firmware notes and a way to report unknown
  codes.
* **Manual licensing**: library text must be our own wording with citations,
  not copied manual text.
* **False positives in layer 2**: needs a learning period (2-4 weeks) before
  alerts are shown, and a way for the user to dismiss/mute a check.
* **Hardware limits**: Raspberry Pi 3/4 and low-end NAS devices may be too
  slow for layer 3; layers 1-2 must not depend on it.

## 10. Sources

* GPVS-Faults dataset: https://data.mendeley.com/datasets/n76t439f65/1
* XGBoost on GPVS-Faults: https://github.com/mithilyr/pv-fault-api
* Variational autoencoder PV fault monitoring: https://www.sciencedirect.com/science/article/abs/pii/S019689042400606X
* PV thermal image detector (YOLOv3): https://github.com/RentadroneCL/Photovoltaic_Fault_Detector
* Hugging Face Space "PV Fault Detector": https://huggingface.co/spaces/vyshu2k07/PV-Fault-Detector
* Deye three-phase Modbus protocol: https://forum.iobroker.net/assets/uploads/files/1712644425833-c3ca14a0-178c-4f68-be8c-fa68a414b97b-deye-sun-inverter-modbus-en.pdf
* Deye F-code reference: https://hub.suncloudenergy.com.au/troubleshooting/fault-codes-reference/
* Huawei SUN2000 Modbus interface definitions: https://forum.iobroker.net/assets/uploads/files/1732790783983-sun2000ma-v100r001c00spc166-modbus-interface-definitions.pdf
* Huawei register map: https://modbusmanager.com/huawei-sun2000-modbus.html
* Sungrow register map: https://modbusmanager.com/sungrow-inverter-modbus.html
* Sungrow residential hybrid protocol: https://community-openhab-org.s3.dualstack.eu-central-1.amazonaws.com/original/3X/4/9/4925f252c30831504db8fdcb7f8ae5c81a98fea7.pdf
* Growatt fault code discussion: https://community.home-assistant.io/t/growatt-inverter-faultcode-in-esphome/818206
* Growatt SPH-TL3 fault registers issue: https://github.com/0xAHA/Growatt_ModbusTCP/issues/518
* Raspberry Pi 5 LLM benchmarks: https://tinyweights.dev/posts/run-llms-raspberry-pi-5/
* Raspberry Pi llama.cpp real-prompt measurements: https://www.stratosphereips.org/blog/2026/11/29/summarizing-security-alerts-on-a-raspberry-pi-part-1
