# A job-training program and later earnings

A workforce program analyst wants to know whether a subsidized job raised
participants' earnings two years later. In the mid-1970s, the National
Supported Work Demonstration in the US randomly offered eligible applicants
9 to 18 months of guaranteed work. The control group received no offer.
This case uses the widely studied subsample of 445 men with 1974 earnings
recorded. [Original evaluation](https://www.jstor.org/stable/1806062)
and [subsample definition](https://doi.org/10.1080/01621459.1999.10473858)

## Prepare the export

Install the command from the [README](../README.md#install). Start in an
empty directory. The file is a 4 KB R data file from the read-only
GitHub mirror of CRAN's MIT-licensed `causaldata` teaching package.
The data are public research data with no separate licence, so cite
the studies above and do not treat them as relicensed.
File downloaded on 2026-12-11.

```sh
curl -fL https://raw.githubusercontent.com/cran/causaldata/6d25e70297812a2e89a1a20e3bc24b32f6d3fbaf/data/nsw_mixtape.rda \
  -o nsw.rda
uv run --with pyreadr --with pandas python - <<'PY'
import pyreadr
d = pyreadr.read_r('nsw.rda')['nsw_mixtape']
d['unit_id'] = range(1, len(d) + 1)
d['arm'] = d.treat.map({1: 'treatment', 0: 'control'})
d[['unit_id', 'arm', 're78']].rename(columns={'re78': 'earnings_1978'}).to_csv('earnings.csv', index=False)
PY
```

The file has no person ID, so row numbers serve as IDs. `earnings_1978`
is 1978 earnings in 1982 US dollars. People with no earnings are kept as zero.

## Run and read the result

```sh
abtest-workbench analyze-continuous --input earnings.csv --metric-column earnings_1978
```

```text
Estimated average difference in earnings_1978: +1794 (treatment minus control).
Mean was 4555 in control and 6349 in treatment.
95% confidence interval: 474 to 3115.
Analyzed 260 control and 185 treatment rows. Use --details for JSON.
```

The program group earned about $1,800 more on average in 1978. The interval
excludes zero. It is wide, from about $470 to $3,100, because earnings vary a lot
and the sample is small. A Welch t-test in R, loading `nsw.rda` directly, gave the same
difference, 1794.34, and interval, 474.01 to 3114.67.

The release has no assignment ledger, so the tool cannot check the arm
split or outcome coverage. This comparison
cannot say which part of the program helped, whether the gain lasted, or
whether it would hold for women or other groups the subsample leaves out.
