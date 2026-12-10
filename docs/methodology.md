# Statistical methodology

## Design and estimand

The outcome is one matured binary observation per randomized unit. The primary
effect is the risk difference, treatment event rate minus control event rate.
An effect of 0.01 represents one percentage point. Define eligibility, the
randomization unit, outcome window, metric, significance level and stopping rule
before launch. The methods assume a stable treatment definition, complete
outcomes for the analyzed units and no interference across units.

Use the independent design for fixed-horizon inference on independently
assigned units. Use the randomized-pairs design when each pair was formed before
assignment and an independent fair coin chose which member received treatment.
Reconcile the complete prefix of matured pairs with a roster frozen before
outcomes were inspected. The audit checks unit IDs, arms and order against the
roster. Its digest identifies the supplied roster. Randomization and timing
records establish whether the roster was genuinely predeclared. Clustering,
interference, outcome-dependent filtering, adaptive assignment probabilities
and multiple primary metrics require additional design work.

## Power and sample size

The planner uses a two-sided normal approximation for an independent two-arm
score test. Given baseline risk $p_C$, alternative risk $p_T$, control and
treatment sample sizes $n_C$ and $n_T$, and $N=n_C+n_T$, define

$$
p_*=\frac{n_Cp_C+n_Tp_T}{N},\qquad
s_0^2=p_*(1-p_*)\left(\frac{1}{n_C}+\frac{1}{n_T}\right),\qquad
s_A^2=\frac{p_C(1-p_C)}{n_C}+\frac{p_T(1-p_T)}{n_T}.
$$

The power calculation sums the probabilities in both rejection tails of a
normal random variable with mean $p_T-p_C$ and variance $s_A^2$, using critical
values $\pm z_{1-\alpha/2}s_0$. The plan resolves a total and integer arm sizes
at the requested allocation. It is an approximate fixed-horizon calculation.
Paired sequential power depends on the discordance process and stopping rule.
Planning inputs are assumptions and can be varied to assess sensitivity.
[R `power.prop.test`](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/power.prop.test.html)
[statsmodels `power_proportions_2indep`](https://www.statsmodels.org/stable/generated/statsmodels.stats.proportion.power_proportions_2indep.html)

## Allocation integrity and fixed-horizon inference

The sample ratio mismatch (SRM) diagnostic compares the observed treatment
count with the binomial distribution implied by the declared treatment share
and the number of units screened. Its two-sided exact p-value uses probability ordering.
The report also exposes the Pearson statistic as an allocation discrepancy
summary. This screen is calibrated for independent assignment with a fixed
probability. Use assigned-unit counts before any outcome filtering and
investigate flags before interpreting effects. The optional independent-design
assignment ledger supplies those counts and audits missing outcomes, unexpected
IDs and arm mismatches. Without it, the check covers only the outcome export.
The archival example screens the retained two-arm split against nominal balance.
Matched-pair integrity requires one control and one treatment per completed pair.
[Fabijan et al. (2019)](https://doi.org/10.1145/3292500.3330722)
[R `binom.test`](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/binom.test.html)

The raw independent-arm analysis uses the two-sided pooled score test without
continuity correction. Its risk-difference interval uses Newcombe's method 10,
which combines Wilson score limits for the individual arm proportions. The
interval and test come from different constructions, so decisions near the
threshold can differ. The report withholds fixed-sample inference when the export
misses the declared horizon, the allocation or ledger audit flags a problem,
or any arm has fewer than five observed events or non-events. An available
risk difference may still be shown descriptively. The archival analysis is
retrospective.
[R `prop.test`](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/prop.test.html)
[Newcombe (1998)](https://pubmed.ncbi.nlm.nih.gov/9595617/)

### Historical example

The [2008 MineThatData trial](https://blog.minethatdata.com/2008/03/minethatdata-e-mail-analytics-and-data.html)
randomized 64,000 customers among three arms. The demo compares men's merchandise
email with no email. Across 42,613 customers in those two arms, the two-week site
visit rate was 18.28% vs. 10.62%, a lift of 7.66 percentage points with a 95%
interval of 7.00 to 8.32. The same-cohort CUPED variance estimate fell 0.39%
using prior-year spending. Neither purchase-channel interaction versus Web
crossed the Holm threshold. The archive has no assignment or event timestamps,
so it cannot show when the experiment could have stopped early. See the
[data notes](../data/README.md) for the source, reuse terms and independent
checks on the published rates.

## CUPED

The covariate must be measured before assignment and available for the full
eligible cohort. The report predefines a pilot split by a stable hash of unit
identifiers. The pilot fits a common within-arm slope $\hat\theta$ from a linear
model with an arm indicator and the covariate. It supplies a pilot covariate mean
$\bar X_P$. On the disjoint analysis cohort, the adjusted outcome is

$$Y^*=Y-\hat\theta(X-\bar X_P).$$

The treatment effect is the difference in adjusted arm means. Welch's t test
and interval treat the pilot-fitted transformation as fixed. The report compares
the estimated sampling variance of the adjusted and raw effects on the same
held-out units, reporting $1-\widehat{\mathrm{Var}}(\hat\Delta_{\rm adjusted})/
\widehat{\mathrm{Var}}(\hat\Delta_{\rm raw})$. Negative values indicate a higher
estimated variance after adjustment. The pilot consumes units, so a reduction
on that held-out cohort can coexist with lower precision than the full-cohort
raw analysis. An undersized pilot leaves CUPED unavailable without interrupting
the primary report. Sparse holdout cells also withhold nominal tests and
intervals. When disclosure permits, numeric output exposes both variance
estimates and labels adjusted arm means as scores. The fixed-horizon raw
analysis remains primary.
[Deng et al. (2013)](https://doi.org/10.1145/2433396.2433413)
[SciPy `ttest_ind`](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.ttest_ind.html)

## Segments and multiplicity

Use one predeclared categorical field and, for interaction contrasts, fix a
reference category before examining outcomes. Each segment's two-arm effect
uses the same score test and Newcombe interval as the raw analysis. An
interaction compares that segment's risk difference with the reference risk
difference. Its normal approximation sums the four independent arm-by-segment
variance estimates, $\hat p(1-\hat p)/n$. A significant effect in one segment and
an inconclusive effect in another can occur under a common effect. The
interaction test directly addresses variation in treatment effects.

Holm adjustment is applied to the within-segment p-values and, separately, to
the reference interactions. Sparse groups remain in their family's count via
an internal p-value of one. Displayed intervals are pointwise. The familywise
protection is per family and assumes valid individual p-values. Segment effects
and interactions are exploratory in the retrospective Hillstrom example.
Shareable reports omit the labels and estimates of segments with fewer than
five observations in any arm-by-outcome cell. Where necessary, complementary
rows are omitted so that aggregate totals cannot isolate a single suppressed
segment or a small pooled cell. Shareable reports also suppress sparse overall
outcomes and their derived statistics. Related contrasts are withheld, and the
Holm family remains complete. A reference absent from the export leaves the
within-segment family available and the reference contrasts unavailable.
[Holm (1979)](https://www.jstor.org/stable/4615733)

## Anytime-valid paired e-test

A completed pair contributes a treatment win if only treatment has the event,
a control win if only control has the event, and a tie otherwise. Under the
paired sharp null of no effect on any unit, the two winners are equally likely
conditional on a discordant pair and past observations. The same calculation
applies under a sequential model where this conditional fairness property holds.
Under a weaker null that only the average effect is zero, conditional fairness
can fail and the paired e-test need not control false positives.
[Rosenbaum and Silber (2009), section 2.2](https://pmc.ncbi.nlm.nih.gov/articles/PMC3416023/)

For any hypothetical probability $q$ of a treatment win on discordant pairs,
the likelihood-ratio factors are $2q$ for a treatment win, $2(1-q)$ for a
control win, and one for ties. Each factor has conditional mean one under the
null. Mixing the product over a symmetric $\mathrm{Beta}(1/2,1/2)$ law yields
the two-sided evidence process. For $w$ treatment wins and $l$ control wins,

$$
E=2^{w+l}\frac{B(w+1/2,l+1/2)}{B(1/2,1/2)}.
$$

The mixture starts at one and is a nonnegative null martingale. Ville's
inequality bounds the probability that it ever reaches $1/\alpha$ by $\alpha$.
The associated anytime p-value is the inverse running maximum of $E$, capped
at one. The threshold tests for evidence of a difference and is unsigned.
The cumulative raw difference provides descriptive direction. Validity requires
the specified pair design and time order. Shareable reports omit exact first
crossing and pair-level traces, and can withhold aggregate evidence when any
paired outcome cell is small. The internal trace exposes ordered outcome evidence.
Use a separate method when a confidence sequence for the effect size is required.
[Howard et al. (2020), Lemma 1](https://doi.org/10.1214/18-PS321)
[Johari et al. (2022)](https://doi.org/10.1287/opre.2021.2135)

## Monitoring benchmark

![False-positive rates at 20 scheduled looks and detection rates under simulated lifts of one, two, and four percentage points.](figures/false-positive-rates.png)

At a 5% threshold, the exact paired test flagged 19.40% of no-email replays
when checked at each look and 4.30% when checked only at the planned end. The
anytime-valid e-test flagged 0.73%. In the separate two-point-lift simulation,
the planned paired test detected 51.23% of runs, the exact test that divided the
error budget across 20 looks detected 23.18%, and the e-test detected 12.90%.
Each scenario used 4,000 replications of 2,000 pairs. The `demo` command writes
benchmark numbers to `results.json`.

Every replica uses the same schedule for six policies. At a planned horizon,
each fixed-sample policy checks a single two-sided p-value. The exact paired
policy uses a binomial sign test on discordant pairs, also known as the exact
McNemar test. At each scheduled look with $d$ discordant pairs and $w$ treatment
wins, the null model is $W\sim\operatorname{Binomial}(d, 1/2)$. The pooled-score
policy instead assumes independent arms and has approximate calibration.
The repeated policies compare the corresponding fixed-sample p-values to the
same unadjusted threshold at every look. The e-test checks $E\ge1/\alpha$ on the
same grid. Paired report mode can evaluate the e-test at every completed pair.
[Fay and Lumbard (2021)](https://pmc.ncbi.nlm.nih.gov/articles/PMC9447366/)
[statsmodels exact McNemar test](https://www.statsmodels.org/stable/generated/statsmodels.stats.contingency_tables.mcnemar.html)

The equal-spend exact paired policy allocates $\alpha/K$ to each of the $K$
prespecified looks and rejects at the first exact p-value at or below that
threshold. Under the paired sharp null, the exact test at each fixed look has
rejection probability at most its allocation. The union bound gives
$\Pr_0(\text{any rejection})\le\sum_{j=1}^K\alpha/K=\alpha$, including when
the looks share observations. All $K$ looks, including the final one, use the
same threshold. This finite-horizon policy requires the look schedule to be
fixed before monitoring. Its allocation applies only to the specified looks.
[R Bonferroni p-value adjustment](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/p.adjust.html)

The simulation generates two independent Bernoulli outcomes of the same risk
in each pair. The replay uses a fixed random sample of observed no-email
Hillstrom outcomes, paired in a fixed random order. Each replica independently
reassigns the treatment label within those pairs while keeping outcomes fixed.
Fixed outcomes encode a sharp null for the reassignment design. The source
archive has no usable assignment or event timestamps. The replay estimates how
these rules behave under the artificial pair process conditional on this sample
and pairing. The treatment result from the original email experiment remains a
separate retrospective analysis.
[Original Hillstrom challenge](https://blog.minethatdata.com/2008/03/minethatdata-e-mail-analytics-and-data.html)
[Rosenbaum and Silber (2009), section 2.2](https://pmc.ncbi.nlm.nih.gov/articles/PMC3416023/)

The alternative simulations use independent Bernoulli outcomes at the
configured baseline and shifted treatment rate. The CLI `demo` sets 10% control
and 12% treatment for its primary alternative and defaults to 4,000 replications
per scenario. The Python `run_benchmark` defaults are 5% control, 7% treatment and
2,000 replications per scenario. Both defaults use 20 scheduled looks through
2,000 pairs. The sensitivity grid evaluates lifts of 1, 2 and 4 percentage points
with the same control risk, horizon and look schedule. A lift that places the
treatment risk outside the open unit interval is omitted from the grid. When
the primary lift matches a grid point, that point uses the primary simulation.

Power in these simulations means rejection by the horizon. Median time to
detection is reported in pairs among detecting runs, which can be different
subsets across rules. The planned exact, equal-spend exact and anytime-valid
policies each control false alarms at or below the same nominal alpha under
their paired null and design conditions. The repeated unadjusted policies
operate at a higher null rejection rate in these scenarios.

The benchmark gives counts, rates and pointwise 95% Wilson intervals for the final
Monte Carlo rates. The intervals quantify finite-replication noise. Methods
share replicas, so interval overlap alone does not test a difference between
methods. The error guarantee for the e-test follows from the martingale.
The planned and equal-spend exact guarantees follow from the fixed-look
randomization distribution and the union bound. Simulation results describe
the chosen risks, horizon and look schedule.
[Wilson (1927)](https://doi.org/10.1080/01621459.1927.10502953)
