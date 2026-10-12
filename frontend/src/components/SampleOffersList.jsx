import React from 'react';

const formatINR = (amount) => {
  const num = Number(amount);
  if (Number.isNaN(num)) return `₹${amount}`;
  return new Intl.NumberFormat('en-IN', {
    style: 'currency',
    currency: 'INR',
    minimumFractionDigits: 2,
  }).format(num);
};

export default function SampleOffersList({ offersState }) {
  const { loading, error, items } = offersState;

  return (
    <section className="inventory-card" aria-label="Sample Supplier Inventory">
      <div className="inventory-header">
        <div>
          <h2>Sample Supplier Offers (Demonstration Data)</h2>
          <p className="subtitle">
            Retrieved live from PostgreSQL <code>supplier_offers</code> table. Clearly labelled mock/demo records for testing constraint rules.
          </p>
        </div>
      </div>

      {loading && (
        <div className="state-box state-loading">
          Fetching sample supplier offers from backend...
        </div>
      )}

      {!loading && error && (
        <div className="alert-banner alert-error" role="alert">
          <strong>Unable to Load Inventory:</strong> {error}
        </div>
      )}

      {!loading && !error && items.length === 0 && (
        <div className="state-box state-empty">
          No supplier offers found in database. Run the sample seeding script to populate demonstration offers.
        </div>
      )}

      {!loading && !error && items.length > 0 && (
        <div className="table-wrapper">
          <table className="offers-table">
            <thead>
              <tr>
                <th>Supplier Name</th>
                <th>Product</th>
                <th>Unit Price (INR)</th>
                <th>Available Stock</th>
                <th>Delivery Estimate</th>
                <th>Rating</th>
                <th>Locations</th>
                <th>Supplier Status</th>
              </tr>
            </thead>
            <tbody>
              {items.map((offer) => (
                <tr key={offer.id} className={!offer.is_supplier_active ? 'row-inactive' : ''}>
                  <td className="font-medium">{offer.supplier_name}</td>
                  <td>{offer.product_name}</td>
                  <td className="font-mono">{formatINR(offer.unit_price)}</td>
                  <td>{offer.available_stock} units</td>
                  <td>{offer.delivery_days} days</td>
                  <td>{Number(offer.supplier_rating).toFixed(2)} / 5.0</td>
                  <td>
                    {Array.isArray(offer.supplier_locations)
                      ? offer.supplier_locations.join(', ')
                      : ''}
                  </td>
                  <td>
                    {offer.is_supplier_active ? (
                      <span className="tag tag-active">Active</span>
                    ) : (
                      <span className="tag tag-inactive">Inactive</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
