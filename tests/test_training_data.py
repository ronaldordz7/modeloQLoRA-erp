
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from data.prepare_training_data import load_split, tokenizer
from training.dynamic_sql_collator import DynamicSQLCollator

# load_split exige ahora la ruta explícita (sin rutas implícitas): TRAIN v1.7 de la rejilla, contrato 1.0.
TRAIN = ROOT / "data/processed/v1.7_json_v1.0_balanced/train_xiyansql.jsonl"


def test_completion_only_labels():
    examples = load_split("train", TRAIN, "1.0")

    for example in examples:
        ids = example["input_ids"]
        labels = example["labels"]

        assert len(ids) == len(labels)
        assert len(ids) == len(example["attention_mask"])

        supervised = [
            i for i, label in enumerate(labels)
            if label != -100
        ]

        assert supervised
        first = supervised[0]

        assert all(label == -100 for label in labels[:first])
        assert labels[first:] == ids[first:]


def test_dynamic_padding():
    examples = load_split("train", TRAIN, "1.0")
    collator = DynamicSQLCollator(tokenizer.pad_token_id)

    batch = collator([examples[0], examples[1]])

    assert batch["input_ids"].shape[0] == 2
    assert batch["input_ids"].shape == batch["labels"].shape
    assert batch["input_ids"].shape == batch["attention_mask"].shape

    for i, example in enumerate(examples[:2]):
        length = len(example["input_ids"])

        assert batch["attention_mask"][i, :length].all()
        assert not batch["attention_mask"][i, length:].any()
        assert (batch["labels"][i, length:] == -100).all()
