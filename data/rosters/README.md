# Member Rosters

A roster is a CSV file that lists who can receive invites. Copy `roster_template.csv`, replace the example rows with real people, and upload it from the dashboard.

| Column | What to Put |
| --- | --- |
| `name` | The member's full name |
| `email` | The address that receives invites, one row per address |
| `department` | A department such as `Logistics`, or `Parent - Child` such as `Industrial - Outreach` |

1. Keep the first line exactly as `name,email,department`.
2. Save the file as UTF-8 CSV.
3. **An upload replaces the whole list**, so include every member each time.
4. Each email address may appear **only once**, or the upload fails.
5. **Never commit a real roster.** It holds personal data.

## Current Departments

`roster_template.csv` has one example row for each department the committee uses. Spell a department the same way in every row, or the app treats it as a separate one. New departments need no code change.

## Test Files

The other CSV files here are made-up test data. Do not send invites to them.
