# Grinding direction and ceramic strength

A process engineer wants to know whether grinding ceramic bars lengthwise
yields stronger bars than grinding them crosswise. The National Institute
of Standards and Technology (NIST) published a modified extract from a
silicon nitride experiment. The experiment ran 32 settings in random order. Each
strength value is an average of 15 measurements. [NIST experiment](https://itl.nist.gov/div898/handbook/pri/section4/pri471.htm)

## Prepare the export

Install the command from the [README](../README.md#install). Start in an
empty directory. Download the 2,294-byte text file from the NIST handbook.
NIST permits reuse with credit. [NIST data reuse terms](https://www.nist.gov/open/license)

`ORDER` is the run ID. `X4` gives the grinding direction, with -1 for
lengthwise (treatment) and +1 for crosswise (control). `Y` is the published
strength. The command keeps one row per run and strips carriage returns.
File downloaded and converted to CSV on 2026-12-11.

```sh
curl -fL https://www.itl.nist.gov/div898/handbook/datasets/CERAMIC.DAT \
  -o ceramic.dat
awk '
BEGIN { OFS=","; print "unit_id","arm","strength" }
{ sub(/\r$/, "") }
($1 == -1 || $1 == 1) && NF == 7 { print $7, ($4 == -1 ? "treatment" : "control"), $6 }
' ceramic.dat > strength.csv
```

## Run and read the result

```sh
abtest-workbench analyze-continuous --input strength.csv --metric-column strength
```

```text
Estimated average difference in strength: +198.5 (treatment minus control).
Mean was 447.7 in control and 646.1 in treatment.
95% confidence interval: 162.2 to 234.8.
Analyzed 16 control and 16 treatment rows. Use --details for JSON.
```

Lengthwise runs averaged 198.5 higher on the handbook's strength scale.
Both directions used the same combinations of speed, feed rate, wheel grit,
and batch. The Welch interval for this pooled comparison stays above zero.
To see how the difference changes with grit or another setting, use the
handbook's factorial analysis. Other ceramics would need their own tests.
