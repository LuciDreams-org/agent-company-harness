---
name: code-review
description: Review a diff of the store code for bugs before it goes to the checker.
---

# Code review

1. Read the whole diff, then the files it touches.
2. Look for broken paths, missing error handling and changed behaviour nobody asked for.
3. Run the test command. A red test stops the task.
4. Leave the review in `review.md`.
