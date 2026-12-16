# What can transfer to AI Study Tutor?

The [tutor](../../ai-tutor-god/README.md) already knows which strokes and notes changed. Its board can use those events directly. A desktop recording needs pixel comparisons because it lacks that structure.

| Harness observation | Tutor experiment | Check |
| --- | --- | --- |
| Spoken references often follow the action | Compare the final snapshot with a recent board state plus the final snapshot when the student says “this” | Which line did the tutor identify? |
| A small change is lost in a large view | Include a local crop with enough surrounding equation context | Did it read the sign correctly? |
| A user corrects a mistake before asking | Preserve the edit order and label the latest state clearly | Did the tutor avoid correcting work already fixed? |

Start with synthetic examples and a fixed image budget. Vary one thing at a time. Check response quality, latency and cost before changing defaults. Coding feedback can suggest what to test. Learning outcomes need separate evidence from tutoring.

Keep any future common interface small — timestamps, source bounds, event reason and a way to fetch the relevant view. Wait for both implementations before extracting a shared library. Both projects should work independently.
