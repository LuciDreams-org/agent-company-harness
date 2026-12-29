# Example job scripts

These stand in for the business scripts a real company already runs. Each one prints a line and exits 0.
Set `HARBOR_FAIL=<script name>` to make that script fail, which is how the tests turn a failed job into a
task for its owner. They read and write nothing.
