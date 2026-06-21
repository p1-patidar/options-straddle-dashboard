"""
Interactive ATM Straddle Candlestick Chart Application
Built with Dash and Plotly for real-time visualization
"""

import dash
from dash import dcc, html, Input, Output, State, Patch
import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import pandas as pd
from datetime import datetime
import os

from straddle_data_fetcher import StraddleDataFetcher
from options_utils import get_symbol_info, get_upcoming_expiries, get_default_expiry

# Initialize Dash app with Bootstrap theme
app = dash.Dash(
    __name__, 
    external_stylesheets=[dbc.themes.DARKLY],
    suppress_callback_exceptions=True
)

# Global data fetcher (will be initialized with SmartAPI in main)
data_fetcher = None

# Chart configuration
CHART_CONFIG = {
    'displayModeBar': True,
    'displaylogo': False,
    'modeBarButtonsToRemove': ['lasso2d', 'select2d'],
    'scrollZoom': True,
    'doubleClick': 'reset',
    'responsive': True,
    'frameMargins': 0  # Reduce margins to prevent unnecessary redraws
}

# Color scheme
COLORS = {
    'background': '#1e1e1e',
    'card_bg': '#2d2d2d',
    'text': '#ffffff',
    'primary': '#00d4ff',
    'success': '#00ff88',
    'danger': '#ff3366',
    'up_candle': '#26a69a',
    'down_candle': '#ef5350'
}

def create_layout():
    """Create the application layout"""
    
    layout = dbc.Container([
        # Header
        dbc.Row([
            dbc.Col([
                html.H1(
                    "📊 ATM Straddle Chart Analyzer",
                    className="text-center mb-2",
                    style={'color': COLORS['primary'], 'fontWeight': 'bold'}
                ),
                html.P(
                    "Real-time candlestick charts for ATM straddle options",
                    className="text-center text-muted mb-4"
                )
            ])
        ]),
        
        # Control Panel
        dbc.Card([
            dbc.CardBody([
                dbc.Row([
                    # Instrument Selection
                    dbc.Col([
                        html.Label("Instrument", className="fw-bold"),
                        dcc.Dropdown(
                            id="instrument-dropdown",
                            options=[
                                {"label": "NIFTY 50", "value": "NIFTY"},
                                {"label": "BANK NIFTY", "value": "BANKNIFTY"},
                                {"label": "SENSEX", "value": "SENSEX"},
                            ],
                            value="NIFTY",
                            clearable=False,
                            style={'color': 'black'}
                        )
                    ], md=3),
                    
                    dbc.Col([
                        html.Label("Expiry", className="fw-bold"),
                        dcc.Dropdown(
                            id="expiry-dropdown",
                            options=[],  # Populated by callback
                            value=None,
                            clearable=False,
                            style={'color': 'black'}
                        )
                    ], md=3),
                    
                    # Straddle Chart Type Selection
                    dbc.Col([
                        html.Label("Straddle Chart", className="fw-bold"),
                        dcc.Dropdown(
                            id='straddle-chart-type-dropdown',
                            options=[
                                {'label': '🕯️ Candlestick', 'value': 'candlestick'},
                                {'label': '📈 Line', 'value': 'line'},
                                {'label': '📊 OHLC', 'value': 'ohlc'},
                                {'label': '🌊 Area', 'value': 'area'}
                            ],
                            value='candlestick',
                            clearable=False,
                            style={'color': '#000'}
                        )
                    ], md=2),
                    
                    # Underlying Chart Type Selection
                    dbc.Col([
                        html.Label("Underlying Chart", className="fw-bold"),
                        dcc.Dropdown(
                            id='underlying-chart-type-dropdown',
                            options=[
                                {'label': '🕯️ Candlestick', 'value': 'candlestick'},
                                {'label': '📈 Line', 'value': 'line'},
                                {'label': '📊 OHLC', 'value': 'ohlc'},
                                {'label': '🌊 Area', 'value': 'area'}
                            ],
                            value='line',
                            clearable=False,
                            style={'color': '#000'}
                        )
                    ], md=2),
                    
                    # Timeframe Selection
                    dbc.Col([
                        html.Label("Timeframe", className="fw-bold"),
                        dcc.Dropdown(
                            id='timeframe-dropdown',
                            options=[
                                {'label': '1 Minute', 'value': '1min'},
                                {'label': '5 Minutes', 'value': '5min'},
                                {'label': '15 Minutes', 'value': '15min'},
                                {'label': '30 Minutes', 'value': '30min'},
                                {'label': '1 Hour', 'value': '1hour'},
                                {'label': '1 Day', 'value': '1day'}
                            ],
                            value='1min',
                            clearable=False,
                            style={'color': '#000'}
                        )
                    ], md=3),
                    
                    # Overlay Toggle
                    dbc.Col([
                        html.Label("Options", className="fw-bold"),
                        dbc.Checklist(
                            options=[
                                {"label": " Overlay Underlying", "value": 1}
                            ],
                            value=[],
                            id="overlay-checklist",
                            switch=True,
                        ),
                        html.Div([
                            dbc.Button(
                                [html.I(className="fas fa-pause me-2"), "Pause Updates"],
                                id="pause-btn",
                                color="warning",
                                size="sm",
                                className="mt-2 me-2"
                            ),
                            dbc.Button(
                                [html.I(className="fas fa-download me-2"), "Download CSV"],
                                id="download-btn",
                                color="success",
                                size="sm",
                                className="mt-2"
                            )
                        ])
                    ], md=2)
                ])
            ])
        ], className="mb-4", style={'backgroundColor': COLORS['card_bg']}),
        
        # Download component (invisible)
        dcc.Download(id="download-data"),
        
        # Info Cards Row
        dbc.Row([
            dbc.Col([
                dbc.Card([
                    dbc.CardBody([
                        html.H6("Current Straddle Price", className="text-muted mb-2"),
                        html.H3(id="current-price-display", children="--", 
                               style={'color': COLORS['primary']})
                    ])
                ], style={'backgroundColor': COLORS['card_bg']})
            ], md=4),
            
            dbc.Col([
                dbc.Card([
                    dbc.CardBody([
                        html.H6("Strike Price", className="text-muted mb-2"),
                        html.H3(id="strike-display", children="--",
                               style={'color': COLORS['success']})
                    ])
                ], style={'backgroundColor': COLORS['card_bg']})
            ], md=4),
            
            dbc.Col([
                dbc.Card([
                    dbc.CardBody([
                        html.H6("Last Updated", className="text-muted mb-2"),
                        html.H3(id="time-display", children="--",
                               style={'color': COLORS['text'], 'fontSize': '1.2rem'})
                    ])
                ], style={'backgroundColor': COLORS['card_bg']})
            ], md=4)
        ], className="mb-4"),
        
        # Main Chart
        dbc.Card([
            dbc.CardBody([
                dcc.Loading(
                    id="loading-chart",
                    type="graph",  # Use 'graph' type to avoid hiding the chart
                    color=COLORS['primary'],
                    children=dcc.Graph(
                        id='main-chart',
                        config=CHART_CONFIG,
                        style={'height': '600px'},
                        animate=False  # Disable default animations for smoother custom updates
                    )
                )
            ])
        ], style={'backgroundColor': COLORS['card_bg']}),
        
        # Auto-refresh interval
        dcc.Interval(
            id='interval-component',
            interval=3*1000,  # milliseconds (3 seconds)
            n_intervals=0
        ),
        
        # Store for pause state
        dcc.Store(id='pause-state', data=False),
        
        # Footer
        html.Footer([
            html.Hr(),
            html.P(
                "💡 Tip: Hover over candles for detailed OHLC information. Use controls to customize your view.",
                className="text-center text-muted small"
            )
        ], className="mt-4")
        
    ], fluid=True, style={'backgroundColor': COLORS['background'], 'minHeight': '100vh', 'padding': '20px'})
    
    return layout


def create_candlestick_chart(df: pd.DataFrame, title: str, show_volume: bool = True):
    """Create a candlestick chart"""
    
    fig = go.Figure()
    
    fig.add_trace(go.Candlestick(
        x=df['timestamp'],
        open=df['open'],
        high=df['high'],
        low=df['low'],
        close=df['close'],
        name='Straddle',
        increasing_line_color=COLORS['up_candle'],
        decreasing_line_color=COLORS['down_candle']
    ))
    
    fig.update_layout(
        title=title,
        title_font_size=20,
        xaxis_title="Time",
        yaxis_title="Price (₹)",
        template='plotly_dark',
        hovermode='x unified',
        plot_bgcolor=COLORS['card_bg'],
        paper_bgcolor=COLORS['card_bg'],
        font=dict(color=COLORS['text']),
        xaxis_rangeslider_visible=False,
        uirevision='constant'  # Preserve zoom/pan on refresh
    )
    
    return fig


def create_line_chart(df: pd.DataFrame, title: str):
    """Create a line chart"""
    
    fig = go.Figure()
    
    fig.add_trace(go.Scatter(
        x=df['timestamp'],
        y=df['close'],
        mode='lines',
        name='Straddle Price',
        line=dict(color=COLORS['primary'], width=2),
        fill='tozeroy',
        fillcolor=f'rgba(0, 212, 255, 0.1)'
    ))
    
    fig.update_layout(
        title=title,
        title_font_size=20,
        xaxis_title="Time",
        yaxis_title="Price (₹)",
        template='plotly_dark',
        hovermode='x unified',
        plot_bgcolor=COLORS['card_bg'],
        paper_bgcolor=COLORS['card_bg'],
        font=dict(color=COLORS['text']),
        uirevision='constant'  # Preserve zoom/pan on refresh
    )
    
    return fig


def create_ohlc_chart(df: pd.DataFrame, title: str):
    """Create an OHLC bar chart"""
    
    fig = go.Figure()
    
    fig.add_trace(go.Ohlc(
        x=df['timestamp'],
        open=df['open'],
        high=df['high'],
        low=df['low'],
        close=df['close'],
        name='Straddle',
        increasing_line_color=COLORS['up_candle'],
        decreasing_line_color=COLORS['down_candle']
    ))
    
    fig.update_layout(
        title=title,
        title_font_size=20,
        xaxis_title="Time",
        yaxis_title="Price (₹)",
        template='plotly_dark',
        hovermode='x unified',
        plot_bgcolor=COLORS['card_bg'],
        paper_bgcolor=COLORS['card_bg'],
        font=dict(color=COLORS['text']),
        xaxis_rangeslider_visible=False,
        uirevision='constant'  # Preserve zoom/pan on refresh
    )
    
    return fig


def create_dual_axis_overlay_chart(straddle_df: pd.DataFrame, underlying_df: pd.DataFrame, 
                                     title: str, straddle_chart_type: str = 'candlestick',
                                     underlying_chart_type: str = 'line'):
    """Create chart with underlying overlay using dual Y-axes"""
    
    # Create figure with secondary y-axis
    fig = go.Figure()
    
    # Add straddle chart (primary y-axis)
    if straddle_chart_type == 'candlestick':
        fig.add_trace(
            go.Candlestick(
                x=straddle_df['timestamp'],
                open=straddle_df['open'],
                high=straddle_df['high'],
                low=straddle_df['low'],
                close=straddle_df['close'],
                name='Straddle',
                increasing_line_color=COLORS['up_candle'],
                decreasing_line_color=COLORS['down_candle'],
                yaxis='y1'
            )
        )
    elif straddle_chart_type == 'line':
        fig.add_trace(
            go.Scatter(
                x=straddle_df['timestamp'],
                y=straddle_df['close'],
                mode='lines',
                name='Straddle',
                line=dict(color=COLORS['primary'], width=2),
                fill='tozeroy',
                fillcolor=f'rgba(0, 212, 255, 0.1)',
                yaxis='y1'
            )
        )
    elif straddle_chart_type == 'ohlc':
        fig.add_trace(
            go.Ohlc(
                x=straddle_df['timestamp'],
                open=straddle_df['open'],
                high=straddle_df['high'],
                low=straddle_df['low'],
                close=straddle_df['close'],
                name='Straddle',
                increasing_line_color=COLORS['up_candle'],
                decreasing_line_color=COLORS['down_candle'],
                yaxis='y1'
            )
        )
    elif straddle_chart_type == 'area':
        fig.add_trace(
            go.Scatter(
                x=straddle_df['timestamp'],
                y=straddle_df['close'],
                mode='lines',
                name='Straddle',
                line=dict(color=COLORS['primary'], width=2),
                fill='tozeroy',
                fillcolor=f'rgba(0, 212, 255, 0.2)',
                yaxis='y1'
            )
        )
    
    # Add underlying chart (secondary y-axis)
    if underlying_chart_type == 'candlestick':
        fig.add_trace(
            go.Candlestick(
                x=underlying_df['timestamp'],
                open=underlying_df['open'],
                high=underlying_df['high'],
                low=underlying_df['low'],
                close=underlying_df['close'],
                name='Underlying',
                increasing_line_color='#4caf50',
                decreasing_line_color='#f44336',
                yaxis='y2'
            )
        )
    elif underlying_chart_type == 'line':
        fig.add_trace(
            go.Scatter(
                x=underlying_df['timestamp'],
                y=underlying_df['close'],
                mode='lines',
                name='Underlying',
                line=dict(color=COLORS['success'], width=2),
                yaxis='y2'
            )
        )
    elif underlying_chart_type == 'ohlc':
        fig.add_trace(
            go.Ohlc(
                x=underlying_df['timestamp'],
                open=underlying_df['open'],
                high=underlying_df['high'],
                low=underlying_df['low'],
                close=underlying_df['close'],
                name='Underlying',
                increasing_line_color='#4caf50',
                decreasing_line_color='#f44336',
                yaxis='y2'
            )
        )
    elif underlying_chart_type == 'area':
        fig.add_trace(
            go.Scatter(
                x=underlying_df['timestamp'],
                y=underlying_df['close'],
                mode='lines',
                name='Underlying',
                line=dict(color=COLORS['success'], width=2),
                fill='tozeroy',
                fillcolor='rgba(0, 255, 136, 0.1)',
                yaxis='y2'
            )
        )
    
    # Update layout with dual y-axes
    fig.update_layout(
        title=f"{title} with Underlying Overlay",
        title_font_size=20,
        template='plotly_dark',
        hovermode='x unified',
        plot_bgcolor=COLORS['card_bg'],
        paper_bgcolor=COLORS['card_bg'],
        font=dict(color=COLORS['text']),
        xaxis_rangeslider_visible=False,
        height=600,
        uirevision='constant',  # Preserve zoom/pan on refresh
        
        # Primary Y-axis (Straddle)
        yaxis=dict(
            title="Straddle Price (₹)",
            title_font=dict(color=COLORS['primary']),
            tickfont=dict(color=COLORS['primary']),
            side='left'
        ),
        
        # Secondary Y-axis (Underlying)
        yaxis2=dict(
            title="Underlying Price (₹)",
            title_font=dict(color=COLORS['success']),
            tickfont=dict(color=COLORS['success']),
            overlaying='y',
            side='right'
        ),
        
        xaxis=dict(title="Time"),
        
        # Legend positioning
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1
        )
    )
    return fig




# Callback to toggle pause state and update button
@app.callback(
    Output("pause-state", "data"),
    Output("pause-btn", "children"),
    Output("pause-btn", "color"),
    Input("pause-btn", "n_clicks"),
    State("pause-state", "data"),
    prevent_initial_call=True
)
def toggle_pause(n_clicks, is_paused):
    """Toggle pause state for auto-refresh"""
    new_state = not is_paused
    if new_state:
        # Paused
        button_content = [html.I(className="fas fa-play me-2"), "Resume Updates"]
        button_color = "success"
    else:
        # Running
        button_content = [html.I(className="fas fa-pause me-2"), "Pause Updates"]
        button_color = "warning"
    
    return new_state, button_content, button_color


# Callback to control interval based on pause state
@app.callback(
    Output("interval-component", "disabled"),
    Input("pause-state", "data")
)
def control_interval(is_paused):
    """Disable interval when paused"""
    return is_paused


# Callback to populate expiry dropdown
@app.callback(
    [Output("expiry-dropdown", "options"),
     Output("expiry-dropdown", "value")],
    [Input("instrument-dropdown", "value")]
)
def update_expiry_options(symbol):
    """Update expiry dropdown based on selected instrument"""
    if not symbol:
        return [], None
        
    expiries = get_upcoming_expiries(symbol)
    options = [{'label': exp.strftime('%d %b %Y'), 'value': exp.strftime('%Y-%m-%d')} for exp in expiries]
    
    # Default to smart default expiry (next week if today is expired)
    default_expiry = get_default_expiry(symbol)
    default_value = default_expiry.strftime('%Y-%m-%d')
    
    # Ensure default value is in options, if not fallback to first option
    if not any(opt['value'] == default_value for opt in options) and options:
        default_value = options[0]['value']
    
    return options, default_value


# Main Callback to update charts
@app.callback(
    Output("main-chart", "figure"),
    Output("current-price-display", "children"),
    Output("strike-display", "children"),
    Output("time-display", "children"),
    [
        Input("interval-component", "n_intervals"),
        Input("instrument-dropdown", "value"),
        Input("timeframe-dropdown", "value"),
        Input("straddle-chart-type-dropdown", "value"),
        Input("underlying-chart-type-dropdown", "value"),
        Input("overlay-checklist", "value"),
        Input("expiry-dropdown", "value")
    ]
)
def update_chart(n, symbol, timeframe, chart_type, underlying_type, overlay_value, expiry_str):
    """Update the chart with latest data"""
    # DEBUG: Log entry
    try:
        with open("debug_log.txt", "a") as f:
            f.write(f"update_chart called: n={n}, symbol={symbol}, expiry={expiry_str}\n")
            f.write(f"data_fetcher is None: {data_fetcher is None}\n")
    except:
        pass

    if not data_fetcher:
        fig = go.Figure()
        fig.update_layout(
            title="Initializing...",
            template='plotly_dark',
            plot_bgcolor=COLORS['card_bg'],
            paper_bgcolor=COLORS['card_bg']
        )
        return fig, "--", "--", "--"
    
    try:
        # Parse expiry date
        expiry_date = None
        if expiry_str:
            try:
                expiry_date = datetime.strptime(expiry_str, '%Y-%m-%d').date()
            except:
                pass
            
        # Generate data
        straddle_df = data_fetcher.generate_sample_ohlc_data(symbol, timeframe, 100, expiry_date)
        underlying_df = data_fetcher.generate_underlying_ohlc(symbol, timeframe, 100)
        
        # DEBUG: Log data to file
        with open("debug_log.txt", "w") as f:
            f.write(f"Symbol: {symbol}, Timeframe: {timeframe}, Expiry: {expiry_date}\n")
            f.write("Straddle DF Head:\n")
            f.write(str(straddle_df.head()) + "\n")
            f.write("Underlying DF Head:\n")
            f.write(str(underlying_df.head()) + "\n")
            f.write(f"Straddle DF Shape: {straddle_df.shape}\n")
            if not straddle_df.empty:
                f.write(f"First Row: {straddle_df.iloc[0].to_dict()}\n")
        
        # Get current values for the selected expiry (not default expiry!)
        current_underlying = data_fetcher.get_underlying_price(symbol)
        
        # Calculate ATM strike
        atm_strike = 0
        current_straddle = None
        
        if current_underlying:
            from options_utils import get_atm_strike
            atm_strike = get_atm_strike(current_underlying, symbol)
            
            # Calculate straddle for the SELECTED expiry (expiry_date), not default
            if expiry_date:
                call_premium = data_fetcher.get_option_ltp(symbol, atm_strike, 'CE', expiry_date, current_underlying)
                put_premium = data_fetcher.get_option_ltp(symbol, atm_strike, 'PE', expiry_date, current_underlying)
                from options_utils import calculate_straddle_price
                current_straddle = calculate_straddle_price(call_premium, put_premium)
            
        # Create title
        symbol_info = get_symbol_info(symbol)
        title = f"{symbol_info['name']} ATM Straddle ({timeframe})"
        if expiry_date:
            title += f" - Exp: {expiry_date.strftime('%d %b')}"
            
        # Check if overlay is enabled
        show_overlay = 1 in overlay_value if overlay_value else False
        
        if show_overlay:
            # Create dual axis chart
            fig = create_dual_axis_overlay_chart(
                straddle_df, 
                underlying_df, 
                title, 
                chart_type, 
                underlying_type
            )
        else:
            # Create standard chart based on chart type
            if chart_type == 'candlestick':
                fig = create_candlestick_chart(straddle_df, title)
            elif chart_type == 'line':
                fig = create_line_chart(straddle_df, title)
            elif chart_type == 'ohlc':
                fig = create_ohlc_chart(straddle_df, title)
            elif chart_type == 'area':
                fig = create_line_chart(straddle_df, title)  # Area is similar to line
            else:
                # Default to candlestick
                fig = create_candlestick_chart(straddle_df, title)
            
        # Format display values
        straddle_price_text = f"₹{current_straddle:,.2f}" if current_straddle else "--"
        strike_price_text = f"₹{atm_strike:,}" if atm_strike else "--"
        last_updated_text = datetime.now().strftime("%I:%M:%S %p")
        
        return fig, straddle_price_text, strike_price_text, last_updated_text
        
    except Exception as e:
        print(f"Error updating chart: {e}")
        with open("debug_log.txt", "w") as f:
            f.write(f"ERROR: {str(e)}\n")
            import traceback
            f.write(traceback.format_exc())
            
        fig = go.Figure()
        fig.update_layout(
            title=f"Error: {str(e)}",
            template='plotly_dark',
            plot_bgcolor=COLORS['card_bg'],
            paper_bgcolor=COLORS['card_bg']
        )
        return fig, "--", "--", "--"


# Download callback
@app.callback(
    Output("download-data", "data"),
    Input("download-btn", "n_clicks"),
    [
        State("instrument-dropdown", "value"),
        State("timeframe-dropdown", "value"),
    ],
    prevent_initial_call=True
)
def download_ohlc_data(n_clicks, symbol, timeframe):
    """
    Download OHLC data for both straddle and underlying as CSV
    """
    if not data_fetcher or not symbol or not timeframe:
        return None
    
    try:
        # Generate data
        straddle_df = data_fetcher.generate_sample_ohlc_data(symbol, timeframe, 100)
        underlying_df = data_fetcher.generate_underlying_ohlc(symbol, timeframe, 100)
        
        # Add prefix to column names to distinguish
        straddle_df = straddle_df.copy()
        underlying_df = underlying_df.copy()
        
        # Rename columns
        straddle_df.columns = ['timestamp', 'straddle_open', 'straddle_high', 'straddle_low', 'straddle_close', 'straddle_volume']
        underlying_df.columns = ['timestamp', 'underlying_open', 'underlying_high', 'underlying_low', 'underlying_close', 'underlying_volume']
        
        # Merge on timestamp
        combined_df = pd.merge(straddle_df, underlying_df, on='timestamp', how='outer')
        
        # Sort by timestamp
        combined_df = combined_df.sort_values('timestamp')
        
        # Generate filename
        timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"{symbol}_{timeframe}_ohlc_{timestamp_str}.csv"
        
        # Return CSV download
        return dcc.send_data_frame(combined_df.to_csv, filename, index=False)
        
    except Exception as e:
        print(f"Error generating download: {e}")
        return None


# Set the layout
app.layout = create_layout()


def init_data_fetcher(smart_api):
    """Initialize the global data fetcher with SmartAPI instance"""
    global data_fetcher
    data_fetcher = StraddleDataFetcher(smart_api)


if __name__ == '__main__':
    print("⚠️  Please run this app using run_straddle_chart.py")
