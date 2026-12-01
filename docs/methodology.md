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
The paired export must supply the predeclared order and the complete prefix of
matured pairs. Plot and report descriptive effects while monitoring the paired
test. Clustering, interference, outcome-dependent filtering, adaptive assignment
probabilities and multiple primary metrics require additional design work.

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
the primary report. Numeric output exposes both variance estimates and labels
adjusted arm means as scores. The fixed-horizon raw analysis remains primary.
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
segment or a small pooled cell. Related contrasts are withheld, and the Holm
family remains complete. Check the original export and labels before sharing
reports externally.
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
the specified pair design and time order. Use a separate method when a
confidence sequence for the effect size is required.
[Howard et al. (2020), Lemma 1](https://doi.org/10.1214/18-PS321)
[Johari et al. (2022)](https://doi.org/10.1287/opre.2021.2135)

## Monitoring benchmark

Every replica uses the same schedule for five policies. At a planned horizon,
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

The alternative simulation uses independent Bernoulli outcomes at the
configured baseline and shifted treatment rate. The default is 10% control and
12% treatment, with 20 scheduled looks through 2,000 pairs. Power in this
simulation means rejection by the horizon. Median time to detection is reported
in pairs among detecting runs, which can be different subsets across rules.
Repeated unadjusted policies report rejection at an inflated null error rate,
so their alternative rates do not compare power at equal error control.

The report gives counts, rates and pointwise 95% Wilson intervals for the final
Monte Carlo rates. The intervals quantify finite-replication noise. Methods
share replicas, so interval overlap alone does not test a difference between
methods. The error guarantee for the e-test follows from the martingale.
Simulation results describe the chosen risks, horizon and look schedule.
[Wilson (1927)](https://doi.org/10.1080/01621459.1927.10502953)
