# Model report

## Step 1: Read and split the ML table

The script reads `ml_features_race_outcome` from PostgreSQL, then creates the
train, validation, and test DataFrames using the `split` column. The current
table contains 1,200 train rows, 259 validation rows, and 240 test rows; none
of the splits is empty.

## Step 2: Explore the training rows

All four charts use only the 1,200 rows with `split = 'train'`. Validation and
test rows were not used to inspect feature-target relationships. The rain chart
is descriptive only: precipitation is the total over the race weekend and can
include observations after race start, so it is not used as a model feature.

### Target distribution

![Histogram of race points in training rows](figures/target_distribution.png)

Half of the training rows scored zero points, and the distribution has a long
right tail reaching 26 points.

### Points vs. starting grid position

![Race points by starting grid position](figures/points_vs_grid_position.png)

Points tend to decrease as starting position gets farther back (correlation
`-0.59`), and the 25 rows with grid position 0 should be checked rather than
assumed to mean a normal grid start.

### Points vs. recent form

![Race points vs. recent driver form](figures/points_vs_recent_form.png)

Recent form has a positive association with race points (correlation `0.65`),
though results still vary substantially among drivers with similar recent form.

### Points by grid group and weekend rain

![Mean race points by starting-grid group and weekend precipitation](figures/points_by_grid_group_and_rain.png)

Within normal grid groups, mean points are similar for dry and rainy weekends;
the 0-grid group is small (25 rows) and should be interpreted cautiously.

## Step 3: Choose how you'll measure error

The target is a number: points scored per driver per race, ranging from 0 to
26. I will use **mean absolute error (MAE)** to score every model on the
validation rows it has not seen during training. MAE is the average absolute
difference between predicted points and actual points, measured in points;
for example, a 10-point miss counts twice as much as a 5-point miss. I will
choose the model based on validation MAE, not training fit such as R².

## Step 4: Build a baseline

The training rows' average target is **5.05 points**. The baseline predicts
5.05 points for every validation row, without using its features. On the 259
validation rows, this baseline has an **MAE of 5.90 points**. This is the
minimum comparison score for later models: a useful model should have a lower
validation MAE.

## Step 5: Train and compare 3 models

The models below were fit on train rows and evaluated on validation rows using
MAE. The test rows were not used. The feature set excludes `feature_id`,
`race_id`, `driver_id`, `split`, and the target, `target_points`. The database
feature columns are numeric or boolean; missing numeric values are imputed
using training medians. KNN also scales features using training data.

| Model | Validate MAE (points) |
|---|---:|
| Baseline (train mean) | 5.90 |
| Linear regression | 3.28 |
| KNN (k=5) | 3.37 |
| Random forest (300 trees, random_state=42) | 4.06 |

Linear regression has the lowest validation MAE of the three models, narrowly
ahead of KNN; both outperform the training-mean baseline. The random forest
also beats the baseline but has the highest MAE among the three models.

## Step 6: Choose one model and test it once

Linear regression was selected because it had the lowest validation MAE
(**3.28 points**) among the three candidate models. After selecting it, I
scored it once on the held-out 2025 test rows: its test MAE was **3.83 points**
on 240 rows. The test error is **0.55 points higher** (about 17%) than the
validation error. This indicates somewhat worse performance on the later
season; year-to-year changes in drivers, teams, or race conditions may
contribute, though this comparison alone cannot establish the cause.

## Step 7: Explain what the model learned

The following are the five largest linear-regression coefficients by absolute
magnitude. Numeric coefficients describe the predicted point change for a
one-unit increase in that feature when other features are held fixed; month
indicators compare the scheduled month with the model's intercept. They show
associations the model used, not causal effects.

| Feature | Coefficient | Business interpretation |
|---|---:|---|
| `race_month_08` | -1.184 | August races are associated with lower predicted points, all else equal due to having less races. |
| `race_month_03` | +0.563 | March races are associated with higher predicted points, all else equal due to having less races. |
| `season_year` | -0.513 | Later seasons are associated with slightly lower predicted points, after accounting for other features. |
| `grid_position` | -0.392 | Starting one place farther back is associated with 0.392 fewer predicted points. |
| `driver_avg_points_last_3_before_race` | +0.362 | Each additional average point in the driver's previous three races is associated with 0.362 more predicted points. |

## Step 8: Save predictions to PostgreSQL

The pipeline's final model step replaces the `predictions` table with one row
per driver-race result, keyed by `result_id` as a foreign key to
`fact_race_result`. It records the selected model's prediction and the signed
error (`actual - predicted`) for each split. The train errors are in-sample;
only validation and test errors reflect held-out rows. The table contains
1,200 train, 259 validation, and 240 test predictions.

## Limits: what your model can't do, and what data would help most

### What the Model Cannot Do

Weather on racing day isn't always the same. The model cannot predict any crashes, mechanical issues, race-day weather. New drivers also lack the past experience, so the model has nothing to build off of. 

### What the Data would help with

Data that could be used to further strengthen the model would be qualifying and practice pace, car specifics, Did Not Finish (DNF) history, circuit traits, and pre-race weather forecast. 