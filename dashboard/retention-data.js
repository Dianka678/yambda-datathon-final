window.YAMBDA_RETENTION = {
  "revision": "eb2b2586d41846153dfb8d0fd7f63e9509fb5b21",
  "event_sha256": "b92f6c97277a554c8a7d6cfea900eca51639fd53a3e6c4fa58b82e35fd35804d",
  "artist_sha256": "cf1110aa2413ed70008ec9232d395660b2181ffda731002fb74da54e87b6f25d",
  "buckets": [
    65,
    66,
    67,
    68,
    69,
    70,
    71,
    72,
    73,
    74,
    75,
    76,
    77,
    78,
    79,
    80,
    81,
    82,
    83,
    84,
    85,
    86,
    87,
    88,
    89,
    90,
    91,
    92,
    93,
    94,
    95,
    96,
    97,
    98,
    99
  ],
  "day_seconds": 86400,
  "validation_first_day_index": 228,
  "test_first_day_index": 256,
  "feature_groups": {
    "activity": [
      "starts_24h",
      "organic_24h",
      "starts_7d",
      "active_days_7d",
      "minutes_since_listen",
      "starts_1h",
      "starts_6h"
    ],
    "fresh": [
      "organic_1h",
      "organic_6h",
      "distinct_known_organic_artists_6h",
      "max_organic_starts_same_known_artist_6h",
      "organic_unknown_artist_6h"
    ]
  },
  "train_n": 244957,
  "train_positive_rate": 0.742726274407345,
  "validation": {
    "n": 40808,
    "users": 2757,
    "actual_pct": 75.44354048225837,
    "models": {
      "constant": {
        "brier": 0.18539972850784897,
        "log_loss": 0.5577720928181812,
        "roc_auc": 0.5,
        "average_precision": 0.7544354048225838,
        "predicted_pct": 74.27262744073451
      },
      "activity": {
        "brier": 0.1600851850791578,
        "log_loss": 0.48944693443065285,
        "roc_auc": 0.7437098450806819,
        "average_precision": 0.891076755067497,
        "predicted_pct": 74.50246690176157
      },
      "fresh": {
        "brier": 0.1600877227592077,
        "log_loss": 0.4894693563330588,
        "roc_auc": 0.7436653547574779,
        "average_precision": 0.890998351480926,
        "predicted_pct": 74.50759913077896
      }
    },
    "weeks": [
      {
        "week": 33,
        "days": 3,
        "n": 4232,
        "actual_pct": 78.02457466918715,
        "constant_pct": 74.27262744073448,
        "activity_pct": 74.78461895186092,
        "fresh_pct": 74.78609913341823
      },
      {
        "week": 34,
        "days": 7,
        "n": 9974,
        "actual_pct": 75.31582113495088,
        "constant_pct": 74.27262744073451,
        "activity_pct": 74.24810160645693,
        "fresh_pct": 74.25115471967868
      },
      {
        "week": 35,
        "days": 7,
        "n": 10202,
        "actual_pct": 75.65183297392667,
        "constant_pct": 74.27262744073451,
        "activity_pct": 74.6895054325497,
        "fresh_pct": 74.69506210760022
      },
      {
        "week": 36,
        "days": 7,
        "n": 10366,
        "actual_pct": 75.73798958132356,
        "constant_pct": 74.2726274407345,
        "activity_pct": 74.58932616977152,
        "fresh_pct": 74.5941283833617
      },
      {
        "week": 37,
        "days": 4,
        "n": 6034,
        "actual_pct": 72.98641034139874,
        "constant_pct": 74.27262744073451,
        "activity_pct": 74.25958021234429,
        "fresh_pct": 74.27055985721937
      }
    ],
    "brier_delta_fresh_minus_activity": {
      "estimate": 2.5376800498892082e-06,
      "ci95": [
        -2.0841591125940368e-05,
        2.5705097476524972e-05
      ]
    }
  },
  "test": {
    "n": 69588,
    "users": 3180,
    "actual_pct": 74.5243432775766,
    "models": {
      "constant": {
        "brier": 0.1898619947666101,
        "log_loss": 0.5675173018356467,
        "roc_auc": 0.5,
        "average_precision": 0.745243432775766,
        "predicted_pct": 74.2726274407345
      },
      "activity": {
        "brier": 0.15990074898722462,
        "log_loss": 0.4888827772906513,
        "roc_auc": 0.754934124855902,
        "average_precision": 0.891657711280923,
        "predicted_pct": 74.10228703768493
      },
      "fresh": {
        "brier": 0.1598963132212145,
        "log_loss": 0.48886761470727785,
        "roc_auc": 0.7549889306211461,
        "average_precision": 0.8917060565668824,
        "predicted_pct": 74.10725065598398
      }
    },
    "weeks": [
      {
        "week": 37,
        "days": 3,
        "n": 4615,
        "actual_pct": 77.35644637053088,
        "constant_pct": 74.2726274407345,
        "activity_pct": 74.8884669223192,
        "fresh_pct": 74.89038582347612
      },
      {
        "week": 38,
        "days": 7,
        "n": 10603,
        "actual_pct": 75.26171838159011,
        "constant_pct": 74.2726274407345,
        "activity_pct": 74.56661753479312,
        "fresh_pct": 74.57501858813842
      },
      {
        "week": 39,
        "days": 7,
        "n": 10856,
        "actual_pct": 75.09211495946941,
        "constant_pct": 74.2726274407345,
        "activity_pct": 74.25754059807538,
        "fresh_pct": 74.2656527744839
      },
      {
        "week": 40,
        "days": 7,
        "n": 10998,
        "actual_pct": 75.0681942171304,
        "constant_pct": 74.2726274407345,
        "activity_pct": 74.325522689766,
        "fresh_pct": 74.32479556154212
      },
      {
        "week": 41,
        "days": 7,
        "n": 11477,
        "actual_pct": 74.74949899799599,
        "constant_pct": 74.2726274407345,
        "activity_pct": 74.12074532282553,
        "fresh_pct": 74.12574495522682
      },
      {
        "week": 42,
        "days": 7,
        "n": 11567,
        "actual_pct": 72.95755165557189,
        "constant_pct": 74.2726274407345,
        "activity_pct": 73.97881212945595,
        "fresh_pct": 73.987022144525
      },
      {
        "week": 43,
        "days": 6,
        "n": 9472,
        "actual_pct": 72.67736486486487,
        "constant_pct": 74.2726274407345,
        "activity_pct": 72.890747103491,
        "fresh_pct": 72.89233719180139
      }
    ],
    "brier_delta_fresh_minus_activity": {
      "estimate": -4.435766010092642e-06,
      "ci95": [
        -2.3095445290649434e-05,
        1.4361510264237995e-05
      ]
    }
  }
};
