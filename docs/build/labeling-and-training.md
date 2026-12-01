# Season 1 → a disease model trained on your own field (Task 14)

Until this is done, every disease finding on the dashboard says
"suspected — please check". Water stress, hot spots, sprinkler rings, water
advice and blight risk don't depend on it.

## Every week during the season

1. **Walk the flagged spots.** Open the dashboard's hot-spot list and walk to
   each disease/pest spot (it tells you the tower and distance). Note what is
   really there: late blight, early blight, virus (leaf roll / mosaic), wilt,
   pest damage, or nothing.
2. **Export a labeling batch** on the hub:
   ```sh
   cd /opt/pivoteye
   .venv/bin/python scripts/export_for_labeling.py --db /var/lib/pivoteye/hub.db \
       --data /var/lib/pivoteye/data --out ~/label-week-05 --since 2027-01-20 --top 100
   ```
   It picks the 100 highest-scoring photos, the 100 the model is least sure
   about, and 100 random ones, with the model's current boxes pre-drawn.
3. **Label in CVAT** (runs locally on a PC; no cloud needed). Create a task
   with these labels:
   `late_blight, early_blight, virus, wilt, flower, healthy`.
   Zip the exported folder and import it as **YOLO 1.1**. Fix the boxes:
   delete wrong ones, draw missing ones, and use what you saw on the walk to
   decide. Export the finished task as **YOLO 1.1** again.

## End of season: train

On a PC with an NVIDIA graphics card (RTX 3060 or better):

```sh
pip install ultralytics
# put all weekly exports together; hold back ~20 % of photos (whole days,
# not random photos) as a test set the model never trains on
yolo detect train data=potato.yaml model=yolov8s.pt imgsz=640 epochs=100
yolo detect val   data=potato.yaml model=runs/detect/train/weights/best.pt split=test
yolo export model=runs/detect/train/weights/best.pt format=onnx imgsz=640 opset=12
```

Copy `best.onnx` to the hub as `/opt/pivoteye/models/disease.onnx`, with
`labels.txt` listing the labels in the same order, then restart the hub with
`sudo systemctl restart pivoteye-hub`.

## When to trust it

Look at **late blight precision** on the held-back test set: of the spots the
model calls late blight, how many really are? Only when it is **at least
0.8**, set in `/etc/pivoteye/farm.yaml`:

```yaml
disease:
  model_is_field_trained: true
```

Then restart the hub. Write the precision and recall for each disease into
this file, with the date, so next season you can see whether retraining
helped.

| Date | Photos labeled | Late blight P / R | Early blight P / R | Virus P / R | Wilt P / R |
|---|---|---|---|---|---|
| | | | | | |
