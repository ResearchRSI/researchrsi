## Clinical task card (required)
- Population: <who; for pediatric work, the age bands>
- Modality and data: <CT, MRI, X-ray, pathology, EHR or ECG; dataset names and versions>
- Task and output: <segmentation, classification, detection or report; what the model outputs>
- Label source: <how the labels were made; known noise>
- Split policy: patient-level, <sites held out?>; the selection split is distinct from the sealed test split
- External validation set: <name, or "none available" with the consequence stated>
- Clinical decision the primary metric serves: <who changes what they do because of the output>
- Secondary clinical metrics: <calibration (ECE), subgroup performance by age, sex and site, HD95, AUPRC>
- Clinical leakage risks: <scans of one patient across splits, site-specific artifacts, label leakage through metadata>
