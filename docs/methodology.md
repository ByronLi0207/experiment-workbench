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
and total assigned units. Its two-sided exact p-value uses probability ordering.
The report also exposes the Pearson statistic as an allocation discrepancy
summary. This screen is calibrated for independent assignment with a fixed
probability. Use assigned-unit counts before any outcome filtering and
investigate flags before interpreting effects. In the archival example it screens
the retained two-arm split against nominal balance. Matched-pair integrity uses
one control and one treatment per completed pair as a design invariant.
[Fabijan et al. (2019)](https://doi.org/10.1145/3292500.3330722)
[R `binom.test`](https://stat.ethz.ch/R-manual/R-devel/library/stats/html/binom.test.html)

The raw independent-arm analysis uses the two-sided pooled score test without
continuity correction. Its risk-difference interval uses Newcombe's method 10,
which combines Wilson score limits for the individual arm proportions. The
interval and test come from different constructions, so decisions near the
threshold can differ. The report withholds the standard decision if an arm has
fewer than five observed events or fewer than five observed non-events.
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
raw analysis. The fixed-horizon raw analysis remains primary in this package.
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

## False-positive benchmark

Every replica uses the same schedule for all three policies. The fixed-horizon
policy checks the two-sided pooled score p-value at the final planned look.
Repeated fixed-z checks that same p-value at every scheduled look and counts
the first crossing of $\alpha$. The paired e-test checks $E\ge1/\alpha$ at the
same scheduled looks and counts its first crossing. The familiar pooled score
comparator assumes independent arm observations and its null calibration is
approximate. In a real paired analysis, a design-aware fixed-horizon comparator
can use the exact discordance test. In the paired report mode, the e-test can
evaluate each completed pair, while the benchmark uses the common coarser grid.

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

The report gives rejection counts, rates and pointwise 95% Wilson intervals for
the final Monte Carlo rates. These intervals quantify finite-replication noise.
Methods share replicas, so comparing the intervals alone does not test a
difference between methods. The experiment-level error guarantee for the paired
e-test follows from the martingale argument. The two benchmark scenarios
illustrate its behavior under the chosen baseline, horizons and look schedule.
[Wilson (1927)](https://doi.org/10.1080/01621459.1927.10502953)
