export default function PriceCards({ straddlePrice, strike, lastUpdated }) {
    return (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-6">
            {/* Current Straddle Price */}
            <div className="bg-dark-card rounded-lg p-6 shadow-xl">
                <h3 className="text-sm font-medium text-gray-400 mb-2">
                    Current Straddle Price
                </h3>
                <p className="text-3xl font-bold text-primary">
                    {straddlePrice != null ? `₹${straddlePrice.toLocaleString()}` : '--'}
                </p>
            </div>

            {/* Strike Price */}
            <div className="bg-dark-card rounded-lg p-6 shadow-xl">
                <h3 className="text-sm font-medium text-gray-400 mb-2">
                    Strike Price
                </h3>
                <p className="text-3xl font-bold text-success">
                    {strike != null ? `₹${strike.toLocaleString()}` : '--'}
                </p>
            </div>

            {/* Last Updated */}
            <div className="bg-dark-card rounded-lg p-6 shadow-xl">
                <h3 className="text-sm font-medium text-gray-400 mb-2">
                    Last Updated
                </h3>
                <p className="text-3xl font-bold text-gray-300">
                    {lastUpdated || '--'}
                </p>
            </div>
        </div>
    );
}
