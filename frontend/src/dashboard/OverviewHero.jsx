import Figure from '../home/Figure'
import { costText, ratioText } from '../home/format'
import { FactorBars, StatusPills } from './parts'
import { factorPercent, factorTone, percentLabel, quantityFigure } from './metrics'

function KpiCard({ label, testId, children }) {
  return (
    <article className="ov-kpi" data-testid={testId}>
      <p className="ov-kicker">{label}</p>
      {children}
    </article>
  )
}

function manningRows(manning) {
  if (!manning) return []
  return [
    ['Actual', manning.actual ?? '—'],
    ['Standard', manning.standard ?? '—'],
  ]
}

/**
 * The top of the live overview: one large OEE headline with the key figures beside it.
 *
 * Every figure is the engine's own result, already rolled up on the server for the
 * period and scope in the address bar. A figure the server could not produce is
 * shown as "Not available" with its reason, never as 0 and never as 0%. Sales value
 * is absent for a role that may not see money, so its card is not rendered then.
 */
export default function OverviewHero({ kicker, title, subtitle, actuals, headline }) {
  if (!actuals) return null
  const percent = factorPercent(actuals.oee)
  const tone = factorTone(percent)
  const good = quantityFigure(headline?.good_output, 'output')
  const manning = headline?.manning
  const rows = manningRows(manning)
  const efficiency = ratioText(manning?.labour_efficiency)
  const hasSales = Boolean(headline && 'sales_value' in headline)
  return (
    <section className="ov-hero" data-testid="actuals-strip" aria-labelledby="actuals-heading">
      <div className="ov-hero-main">
        <div className="ov-hero-name">
          <p className="ov-kicker">{kicker}</p>
          <h2 id="actuals-heading">{title}</h2>
          {subtitle ? <p className="ov-subtitle">{subtitle}</p> : null}
        </div>
        <p className={`ov-hero-oee is-${tone}${percent == null ? ' is-missing' : ''}`} data-testid="hero-oee">
          <span className="ov-hero-value">{percentLabel(percent)}</span>
          <span className="ov-hero-label">OEE</span>
          {percent == null && actuals.oee?.reason_label ? (
            <span className="ov-hero-reason">{actuals.oee.reason_label}</span>
          ) : null}
        </p>
        <FactorBars
          availability={actuals.availability}
          performance={actuals.performance}
          quality={actuals.quality}
        />
      </div>
      <div className="ov-hero-kpis">
        <KpiCard label="Good output" testId="hero-good-output">
          <p className="ov-kpi-value"><Figure figure={good} /></p>
        </KpiCard>
        {hasSales ? (
          <KpiCard label="Sales value" testId="hero-sales-value">
            <p className="ov-kpi-value"><Figure figure={costText(headline.sales_value)} /></p>
          </KpiCard>
        ) : null}
        <KpiCard label="Manning" testId="hero-manning">
          {manning ? (
            <>
              <p className="ov-kpi-value">
                <span className="ov-kpi-number">{manning.active ?? '—'}</span>
                <span className="ov-kpi-unit">active</span>
              </p>
              <dl className="ov-kpi-detail">
                {rows.map(([label, value]) => (
                  <div key={label}>
                    <dt>{label}</dt>
                    <dd>{value}</dd>
                  </div>
                ))}
                <div>
                  <dt>Labour efficiency</dt>
                  <dd><Figure figure={efficiency} /></dd>
                </div>
              </dl>
            </>
          ) : (
            <p className="ov-kpi-value">
              <span className="home-missing-primary">Not available</span>
            </p>
          )}
        </KpiCard>
      </div>
      <div className="ov-hero-foot">
        <StatusPills status={actuals.status} />
      </div>
    </section>
  )
}
