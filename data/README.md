# MineThatData email experiment

[Kevin Hillstrom's 2008 E-Mail Analytics and Data Mining Challenge](https://blog.minethatdata.com/2008/03/minethatdata-e-mail-analytics-and-data.html) published data for 64,000 customers who had purchased within the previous year. The publisher describes random assignment to three equally planned groups and a two-week outcome window.

## Access and reuse

The publisher invites public analysis of the CSV and provides a no-login download. The source announcement and file do not give an explicit redistribution license. This repository fetches the file on demand and contains no customer-level source rows. The project's MIT license covers its software, and the example reports publish aggregate results. Consult the publisher before redistributing the CSV or repurposing it commercially.

The [original CSV endpoint](http://www.minethatdata.com/Kevin_Hillstrom_MineThatData_E-MailAnalytics_DataMiningChallenge_2008.03.20.csv) is over HTTP. The downloader accepts exactly 3,964,977 bytes with SHA-256 `0e5893329d8b93cefecc571777672028290ab69865718020c78c7284f291aece`. The digest can also be checked against [libuplift's independently published loader](https://uplift-sklearn.readthedocs.io/en/latest/_modules/libuplift/datasets/Hillstrom.html). Before downloading, the client checks the publisher's robots rules and paces requests. It caches only verified bytes, and a completed download is reused on subsequent runs.

```sh
uv run python data/download.py
uv run python data/download.py --offline
```

If the publisher is unavailable, place a previously obtained, unmodified copy of the source CSV at `.cache/hillstrom.csv`. Verification still applies. The file is ignored by Git.

## Analysis mapping

| Source field | Workbench use |
| --- | --- |
| `segment` | Compare `Mens E-Mail` (21,307 assigned customers) with `No E-Mail` (21,306). The `Womens E-Mail` arm (21,387) is outside this contrast. Expected treatment share among the two included arms is 0.5. |
| `visit` | Binary indicator of a website visit during the two weeks after the email campaign. |
| `history` | Prior-year customer spend, used as the baseline covariate for CUPED. |
| `channel` | Prior-year purchase channel (`Phone`, `Web`, `Multichannel`), used for the subgroup analysis. |
| Source row number | Generated row locator starting at 1 after the header. The source provides neither customer IDs nor outcome or assignment timestamps. |

The observed analysis uses the full two-week endpoint. The real-data null replay uses the visit outcomes from the release under fresh simulated assignment. The order of that replay represents a simulated monitoring schedule. It cannot reconstruct when the original retailer received results.

[Radcliffe's winning challenge analysis, Table 3](https://stochasticsolutions.com/pdf/HillstromChallenge.pdf#page=4) reports full-sample visit rates of 18.28% in the men's email arm and 10.62% in control, a 7.66 percentage-point lift. The cached-data integration test checks those independently published values.
