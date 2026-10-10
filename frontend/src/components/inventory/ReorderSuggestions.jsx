import Icon from '../../icons/Icon'
import LoadState from '../ui/LoadState'
import { useApi } from '../../hooks/useApi'
import { money } from './invFormat'

export default function ReorderSuggestions() {
  const { data, loading, error } = useApi('/api/inventory/ai/reorder-suggestions')
  const suggestions = data?.suggestions ?? []

  return (
    <section className="card" style={{ padding: 16 }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 12 }}>
        <Icon name="spark" size={15} />
        <h3 style={{ margin: 0 }}>Reorder suggestions</h3>
      </div>
      <LoadState loading={loading} error={error}>
        {suggestions.length === 0 ? (
          <p style={{ color: '#9097a5', fontSize: 11, margin: 0 }}>{data?.message || 'Nothing needs reordering right now.'}</p>
        ) : (
          suggestions.map((s) => (
            <div className="inv-suggest" key={s.supplier.id}>
              <h4>{s.supplier.name}</h4>
              <div className="inv-sug-sub">
                Lead time {s.supplier.leadTimeDays} days · {s.supplier.paymentTerms} · estimated {money(s.totalEstimatedCost)}
              </div>
              <table>
                <thead>
                  <tr>
                    <th>SKU</th>
                    <th>Product</th>
                    <th>In stock</th>
                    <th>Reorder point</th>
                    <th>Suggested</th>
                    <th>Cost</th>
                  </tr>
                </thead>
                <tbody>
                  {s.items.map((i) => (
                    <tr key={i.productId}>
                      <td><code>{i.sku}</code></td>
                      <td>{i.name}</td>
                      <td className="inv-low">{i.currentStock}</td>
                      <td>{i.reorderPoint}</td>
                      <td className="inv-num">{i.suggestedQty}</td>
                      <td>{money(i.estimatedCost)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))
        )}
      </LoadState>
    </section>
  )
}
