A plan that `Report.to_substrait` exported in 0.12 or earlier and that holds `greatest` or
`least` means something else to a Substrait consumer than the verified query: Substrait's are
NULL where any argument is, and SQL's skip NULLs. Verify the query and export it again.
`Report.from_substrait` refuses such an export. It knows one by its sverify contract, so a copy
of the plan that was kept without the contract isn't refused, and still has the other meaning.

A Substrait plan from another producer that calls `greatest` or `least` without a signature is
refused. Write `greatest_skip_null` where NULLs are skipped, or `greatest:any` where one NULL
makes the result NULL. Stored tables aren't affected: the plan that sverify records for one is
the same as before.
