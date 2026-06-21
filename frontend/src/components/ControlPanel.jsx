export default function ControlPanel({
    instruments,
    selectedInstrument,
    onInstrumentChange,
    expiries,
    selectedExpiries,
    onExpiryToggle
}) {
    return (
        <div className="bg-dark-card rounded-lg p-6 shadow-xl mb-6">
            <h2 className="text-xl font-bold mb-4 text-white">Data Selection</h2>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                {/* Instrument Selection */}
                <div>
                    <label className="block text-sm font-medium text-gray-300 mb-2">
                        Instrument
                    </label>
                    <select
                        value={selectedInstrument}
                        onChange={(e) => onInstrumentChange(e.target.value)}
                        className="w-full bg-dark rounded-md px-3 py-2 text-white border border-gray-600 focus:border-primary focus:outline-none"
                    >
                        {instruments.map(inst => (
                            <option key={inst.value} value={inst.value}>
                                {inst.label}
                            </option>
                        ))}
                    </select>
                </div>

                {/* Expiry Selection (Checkboxes) */}
                <div>
                    <label className="block text-sm font-medium text-gray-300 mb-2">
                        Expiries (Max 3)
                    </label>
                    <div className="bg-dark rounded-md p-3 border border-gray-600 h-32 overflow-y-auto">
                        {expiries.map(exp => (
                            <div key={exp.value} className="flex items-center mb-2 last:mb-0">
                                <input
                                    type="checkbox"
                                    id={`expiry-${exp.value}`}
                                    checked={selectedExpiries.includes(exp.value)}
                                    onChange={() => onExpiryToggle(exp.value)}
                                    disabled={!selectedExpiries.includes(exp.value) && selectedExpiries.length >= 3}
                                    className="w-4 h-4 text-primary bg-dark border-gray-600 rounded focus:ring-primary disabled:opacity-50"
                                />
                                <label htmlFor={`expiry-${exp.value}`} className="ml-2 text-sm text-gray-300 cursor-pointer">
                                    {exp.label}
                                </label>
                            </div>
                        ))}
                    </div>
                </div>
            </div>
        </div>
    );
}
