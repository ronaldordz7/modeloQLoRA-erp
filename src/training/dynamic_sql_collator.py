
from dataclasses import dataclass

import torch


@dataclass
class DynamicSQLCollator:
    pad_token_id: int

    def __call__(self, features):
        max_length = max(len(f["input_ids"]) for f in features)

        input_ids = []
        attention_mask = []
        labels = []

        for feature in features:
            padding = max_length - len(feature["input_ids"])

            input_ids.append(
                feature["input_ids"]
                + [self.pad_token_id] * padding
            )

            attention_mask.append(
                feature["attention_mask"]
                + [0] * padding
            )

            labels.append(
                feature["labels"]
                + [-100] * padding
            )

        return {
            "input_ids": torch.tensor(
                input_ids, dtype=torch.long
            ),
            "attention_mask": torch.tensor(
                attention_mask, dtype=torch.long
            ),
            "labels": torch.tensor(
                labels, dtype=torch.long
            ),
        }
