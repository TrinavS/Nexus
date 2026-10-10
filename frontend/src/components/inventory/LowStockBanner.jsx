import Icon from '../../icons/Icon'

export default function LowStockBanner({ count, onReview }) {
  return (
    <div className="inv-banner">
      <span>
        <Icon name="alert" size={14} /> <b>{count} product{count === 1 ? '' : 's'}</b> at or below the reorder point. Agents can raise a purchase order or you can adjust stock.
      </span>
      <button className="btn small" onClick={onReview}>
        Review low stock
      </button>
    </div>
  )
}
