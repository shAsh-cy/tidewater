# 0061: What-if payback model in the cost view

Status: accepted

## Context

The cost view needs a what-if panel with two sliders (target file size, reads per day),
computed in the page from the coefficients published in `evidence/cost.json`, and a payback
curve. The cost document carries per-operation predicted and measured requests and six
coefficients. It does not carry the file count before a compaction or a table size, and the
schema is fixed.

## Decision

The panel starts from one measured compaction (`operations[]` with `op == "compact"`, chosen in
a select) and computes, in `web/src/cost/model.ts`:

- rewritten bytes = `measured.bytes_written`
- files before = `measured.class_b / requests_per_file_read`, rounded, at least 1
- files after = rewritten bytes / target size, rounded up
- compaction cost = files after x `requests_per_file_write` Class A + files before x
  `requests_per_file_read` Class B, priced with the selected price table
- saving per full read = (files before - files after) x `requests_per_file_read` Class B, priced
- payback reads = compaction cost / saving per read; payback time = payback reads / reads per day
- time saved per read = (files before - files after) x `per_file_open_ms`

When the target does not reduce the file count the panel says the rewrite never pays back.
The chart plots the one-time cost and the cumulative saving over two and a half times the
payback time (between one hour and ten years). Free allowances and storage dollars are left
out, and the view says so next to the result under "How this is computed". Request dollars in
the comparison table use the same pricing function.

## Rejected alternatives

- Asking the user for table size and file count with more sliders: the specification names two.
- Using `payback_reads` from the document: it is one number per operation and cannot respond to
  the target size slider. It is shown in the table as published.
- Including storage dollars: compaction does not change live bytes in this model, and expiry is
  a separate operation.

## Consequences

"Files before" is an estimate: measured Class B requests include metadata reads, so it runs
high for small compactions. Request to the lead: add `data_files_before` and
`data_files_after` to `CostOperation` so the panel can use measured counts. Revisit when the
cost model publishes more than six coefficients.
