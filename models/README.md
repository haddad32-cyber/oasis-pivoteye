# Disease and pest models

The hub's AI detector (`pivoteye/hub/disease.py`, `OnnxDetector`) loads a YOLOv8-style
ONNX model and runs it on CPU over 640 px tiles of each new color photo. Install the
runtime with `pip install -e ".[ai]"` (onnxruntime).

Expected class labels: `late_blight`, `early_blight`, `virus`, `wilt`, `pest_*`
(for example `pest_aphid`), `flower`, `healthy`. Other labels are ignored.

## Starter model (before season 1 data)

Use a potato leaf-disease YOLO detector (or classifier wrapped as a detector) trained on
a public dataset (PlantVillage / PlantDoc style potato classes), exported to ONNX:

    yolo export model=best.pt format=onnx imgsz=640 opset=12

Copy the file to `models/disease.onnx` on the hub. Public datasets are lab-style leaf
photos, so expect weak accuracy on field images. Every result is labelled
"suspected" while `disease.model_is_field_trained` is `false` in `farm.yaml`.

## Season-1 labeling and retraining

1. Review the saved crops under `<data_dir>/crops/<photo_id>/` and the full photos
   with the agronomist.
2. Label them locally in CVAT (same label names as above) and export in YOLO format.
3. Train on an NVIDIA PC starting from the starter weights, validating on a held-out
   set of the farm's own photos.
4. Export to ONNX (`imgsz=640`) and copy it to the hub as `models/disease.onnx`.
5. Measure late blight precision on the held-out farm photos. Only when it is at
   least 0.8, set in `farm.yaml`:

       disease:
         model_is_field_trained: true

   Until then results stay marked "suspected".
