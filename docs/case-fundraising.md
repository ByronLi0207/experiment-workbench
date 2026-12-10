# A matching offer by mail

A fundraising analyst wants to know whether announcing a match raises the
average donation per letter. A nonprofit randomly sent prior donors a letter
with or without a match offer. This comparison pools all match offers and
uses donations made within one month. [Published study](https://doi.org/10.1257/aer.97.5.1774)

## Prepare the export

Install the command from the [README](../README.md#install). Start in an empty
directory and download the CSV. The underlying data were released under
[CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).
CSV downloaded on 2026-12-10. [Replication data](https://doi.org/10.7910/DVN/27853)

```sh
curl -fL https://raw.githubusercontent.com/gsbDBI/ExperimentData/97a11199ba559f01c7b3803a1493ffa08631732e/Charitable/RawData/charitable.csv \
  -o charitable.csv
awk -F, '
BEGIN { OFS=","; print "unit_id","arm","donation_usd" }
NR > 1 { print NR-1, ($1 == 1 ? "treatment" : "control"), $11 }
' charitable.csv > donations.csv
```

The command uses source row numbers as IDs, `treatment` as the arm and
`out_amountgive` as the donation in US dollars. Keep every letter in the
export, including the rows with recorded zero donations.

## Run and read the result

```sh
abtest-workbench analyze-continuous --input donations.csv --metric-column donation_usd
```

```text
Estimated average difference in donation_usd: +0.1536 (treatment minus control).
Mean was 0.8133 in control and 0.9669 in treatment.
95% confidence interval: -0.003344 to 0.3106.
Analyzed 16,687 control and 33,396 treatment rows. Use --details for JSON.
```

The match letters raised more per letter in this export. The interval
includes zero, so the data are also compatible with a small decrease.
The release provides no separate assignment ledger to verify coverage.
This pooled comparison cannot rank offers. It cannot tell us whether
the campaign paid for itself or how much people gave later.
