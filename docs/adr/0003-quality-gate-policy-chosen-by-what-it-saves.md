# 3. Choose what the quality gate does by what it saves

## Context
Input feeds fail: a forecast feed does not update, a unit changes, a merge fills a block with zeros, a file repeats, a
timestamp shifts by an hour. Detecting a failure is half the job; acting on it costs money too, because the fallback is a
weaker forecast, and every false alarm pays that price on a good day.

## Decision
The gate checks each day's inputs against their recent history and names the feed that failed. Four policies are
compared on dev days with injected faults: alert only, drop the failed feed (a LEAR trained without it), fall back to
the naive forecast, and stand aside. The policy that loses least on fault days plus false alarms is chosen on dev; alert
only wins a tie. Held-out reports what each policy would have earned.

## Consequences
The gate can conclude that it should only alert. That is a valid outcome: a battery schedule depends on the shape of
the day more than its level, so some faults cost little.
