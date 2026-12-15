# Documentation

| Document | What it covers |
|---|---|
| [GETTING_STARTED.md](GETTING_STARTED.md) | Installing, configuring and running the app |
| [Model results](../backend/models/forecaster/metrics.json) | Measured accuracy of the current forecaster |

## submission/
The hackathon submission and its sources:
- `PROJECT_SUBMISSION_DOCUMENT.pdf` and `.tex`: the submission document. Build it from this folder; its figures are in `../images/`.
- `application_techgig_climate.docx`: the application form.
- `fill_application_techgig.py`: fills in that form. Run it from this folder.

These were written before the forecasting rebuild. Their accuracy claims (for example MAE 14.2 AQI and R² 0.91) are not supported by any model in this repository. The [README](../README.md) has the measured results.

## images/
Screenshots and figures used by the submission document. The model plots show the earlier models, not the current forecaster.

## archive/
Audits, plans and walkthroughs from earlier versions of the project, kept for reference. They describe code, models and figures that have since been replaced.
