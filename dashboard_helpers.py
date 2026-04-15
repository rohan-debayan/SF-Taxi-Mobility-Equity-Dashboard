import json
import functools
import pandas as pd
import geopandas as gpd
import plotly.express as px
import plotly.graph_objects as go

_geojson_cache = {}

def get_neighborhood_geojson(con) -> dict:
    if "geojson" not in _geojson_cache:
        df = con.sql(
            "SELECT nhood, ST_AsText(geometry) AS geometry FROM neighborhoods"
        ).df()
        gdf = gpd.GeoDataFrame(
            df,
            geometry=gpd.GeoSeries.from_wkt(df["geometry"]),
            crs="EPSG:4326",
        )
        _geojson_cache["geojson"] = json.loads(gdf.to_json())
    return _geojson_cache["geojson"]

def get_all_neighborhoods(con) -> list[str]:
    return (
        con.sql("SELECT DISTINCT nhood FROM neighborhoods ORDER BY nhood")
        .df()["nhood"]
        .tolist()
    )

_MAP_CENTER = {"lat": 37.76, "lon": -122.44}
_MAP_ZOOM = 11
_MAP_STYLE = "carto-darkmatter"
_MAP_MARGIN = dict(l=0, r=0, t=32, b=0)
_MAP_HEIGHT = 420
_GRAPH_CONFIG = {
    "toImageButtonOptions": {
        "format": "png",
        "width": 1200,
        "height": 800,
        "scale": 2,
    },
    "displayModeBar": True,
}

def _highlight_trace(con, geojson, nhood):
    for feat in geojson["features"]:
        if feat["properties"]["nhood"] == nhood:
            geom = feat["geometry"]
            coords = (
                geom["coordinates"][0]
                if geom["type"] == "Polygon"
                else geom["coordinates"][0][0]
            )
            lons = [c[0] for c in coords] + [None]
            lats = [c[1] for c in coords] + [None]
            return go.Scattermapbox(
                lon=lons,
                lat=lats,
                mode="lines",
                line=dict(width=3, color="#ff4444"),
                hoverinfo="skip",
                showlegend=False,
            )
    return None

def build_trip_choropleth(
    con, geojson, hail_type, month, metric, selected_nhood=None
):
    if metric == "pu":
        table, col = "trip_counts_pu", "trips_pu"
        color_scale = "Viridis"
        title = f"{'Street-Hail' if hail_type == 'Street' else 'App-Based'} Pickups"
    else:
        table, col = "trip_counts_do", "trips_do"
        color_scale = "Cividis"
        title = f"{'Street-Hail' if hail_type == 'Street' else 'App-Based'} Drop-offs"

    df = con.sql(f"""
        SELECT n.nhood, COALESCE(t.{col}, 0) AS trips
        FROM neighborhoods n
        LEFT JOIN {table} t
          ON t.nhood = n.nhood
         AND t.hail_type = '{hail_type}'
         AND t.month = '{month}'
    """).df()

    fig = px.choropleth_mapbox(
        df,
        geojson=geojson,
        locations="nhood",
        featureidkey="properties.nhood",
        color="trips",
        color_continuous_scale=color_scale,
        mapbox_style=_MAP_STYLE,
        center=_MAP_CENTER,
        zoom=_MAP_ZOOM,
        opacity=0.75,
        hover_data={"nhood": True, "trips": True},
        title=f"{title} ({month})",
    )
    fig.update_traces(
        customdata=df[["nhood"]].values,
        hovertemplate="<b>%{customdata[0]}</b><br>Trips: %{z:,}<extra></extra>",
    )

    if selected_nhood:
        trace = _highlight_trace(con, geojson, selected_nhood)
        if trace:
            fig.add_trace(trace)

    fig.update_layout(
        margin=_MAP_MARGIN,
        height=_MAP_HEIGHT,
        coloraxis_colorbar=dict(title="Trips", thickness=15, len=0.6),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font_color="#e0e0e0",
    )
    return fig

def build_demo_choropleth(
    con, geojson, column, baseline_val, legend_title, selected_nhood=None
):
    df = con.sql(f"""
        SELECT nd.nhood,
               ROUND(nd.{column} - {baseline_val}, 1) AS deviation
        FROM nhood_demographics nd
        JOIN neighborhoods n ON nd.nhood = n.nhood
        WHERE nd.total_pop > 0
    """).df()

    max_abs = max(abs(df["deviation"].min()), abs(df["deviation"].max()), 1)

    fig = px.choropleth_mapbox(
        df,
        geojson=geojson,
        locations="nhood",
        featureidkey="properties.nhood",
        color="deviation",
        color_continuous_scale="RdBu",
        range_color=[-max_abs, max_abs],
        color_continuous_midpoint=0,
        mapbox_style=_MAP_STYLE,
        center=_MAP_CENTER,
        zoom=_MAP_ZOOM,
        opacity=0.75,
        title=legend_title,
    )
    fig.update_traces(
        customdata=df[["nhood", "deviation"]].values,
        hovertemplate=(
            "<b>%{customdata[0]}</b><br>"
            "Deviation: %{customdata[1]:+.1f} pp<extra></extra>"
        ),
    )

    if selected_nhood:
        trace = _highlight_trace(con, geojson, selected_nhood)
        if trace:
            fig.add_trace(trace)

    fig.update_layout(
        margin=_MAP_MARGIN,
        height=_MAP_HEIGHT,
        coloraxis_colorbar=dict(title="Dev (pp)", thickness=15, len=0.6),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font_color="#e0e0e0",
    )
    return fig

def build_rr_bar_chart(con, month):
    df = con.sql(f"""
        SELECT hail_type, month,
               RR_white_PU, RR_asian_PU, RR_white_DO, RR_asian_DO
        FROM representative_ratios
        WHERE month = '{month}'
    """).df()

    if df.empty:
        return go.Figure().update_layout(
            title="No data", paper_bgcolor="rgba(0,0,0,0)"
        )

    rows = []
    for _, r in df.iterrows():
        for metric_col, label in [
            ("RR_white_PU", "White: Pickups"),
            ("RR_white_DO", "White: Drop-offs"),
            ("RR_asian_PU", "Asian: Pickups"),
            ("RR_asian_DO", "Asian: Drop-offs"),
        ]:
            rows.append(
                {
                    "Hail Type": r["hail_type"],
                    "Metric": label,
                    "RR": round(float(r[metric_col]), 3),
                }
            )
    plot_df = pd.DataFrame(rows)

    fig = px.bar(
        plot_df,
        x="Metric",
        y="RR",
        color="Hail Type",
        barmode="group",
        color_discrete_map={"Street": "#636EFA", "App": "#EF553B"},
        title=f"Representative Ratios: {month}",
    )
    fig.add_hline(
        y=1.0,
        line_dash="dash",
        line_color="#ffd700",
        annotation_text="Perfect Representation (1.0)",
        annotation_position="top left",
        annotation_font_color="#ffd700",
    )
    fig.update_layout(
        yaxis_title="Representative Ratio",
        xaxis_title="",
        height=420,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font_color="#e0e0e0",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0.5, xanchor="center"),
    )
    fig.update_yaxes(gridcolor="rgba(255,255,255,0.1)")
    return fig

def build_rr_heatmap(con):
    df = con.sql(
        "SELECT * FROM representative_ratios ORDER BY hail_type, month"
    ).df()

    if df.empty:
        return go.Figure().update_layout(
            title="No data", paper_bgcolor="rgba(0,0,0,0)"
        )

    labels = []
    z_vals = []
    for _, r in df.iterrows():
        row_label = f"{r['hail_type']}: {r['month']}"
        labels.append(row_label)
        z_vals.append(
            [
                round(float(r["RR_white_PU"]), 3),
                round(float(r["RR_asian_PU"]), 3),
                round(float(r["RR_white_DO"]), 3),
                round(float(r["RR_asian_DO"]), 3),
            ]
        )

    col_labels = ["White PU", "Asian PU", "White DO", "Asian DO"]

    fig = go.Figure(
        data=go.Heatmap(
            z=z_vals,
            x=col_labels,
            y=labels,
            colorscale="RdBu",
            zmid=1.0,
            text=z_vals,
            texttemplate="%{text:.3f}",
            textfont=dict(size=12),
            hovertemplate=(
                "<b>%{y}</b><br>%{x}: %{z:.3f}<extra></extra>"
            ),
            colorbar=dict(title="RR", thickness=15),
        )
    )
    fig.update_layout(
        title="Representative Ratios: All Months",
        height=350,
        margin=dict(l=0, r=0, t=40, b=0),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font_color="#e0e0e0",
        xaxis=dict(side="top"),
    )
    return fig

def build_neighborhood_profile(con, nhood, month):
    demo = con.sql(f"""
        SELECT total_pop, white_pop, black_pop, asian_pop,
               white_pct, black_pct, asian_pct
        FROM nhood_demographics
        WHERE nhood = '{nhood}'
    """).df()

    baselines = con.sql("SELECT * FROM city_baselines").df()

    trips_pu = con.sql(f"""
        SELECT hail_type, month, trips_pu
        FROM trip_counts_pu
        WHERE nhood = '{nhood}'
        ORDER BY month, hail_type
    """).df()

    trips_do = con.sql(f"""
        SELECT hail_type, month, trips_do
        FROM trip_counts_do
        WHERE nhood = '{nhood}'
        ORDER BY month, hail_type
    """).df()

    profile = {"name": nhood, "demographics": {}, "trips": {}, "trend_fig": None}

    if not demo.empty:
        d = demo.iloc[0]
        bw = float(baselines["baseline_white_pct"].iloc[0])
        ba = float(baselines["baseline_asian_pct"].iloc[0])
        profile["demographics"] = {
            "total_pop": int(d["total_pop"]),
            "white_pct": round(float(d["white_pct"]), 1),
            "black_pct": round(float(d["black_pct"]), 1),
            "asian_pct": round(float(d["asian_pct"]), 1),
            "white_dev": round(float(d["white_pct"]) - bw, 1),
            "asian_dev": round(float(d["asian_pct"]) - ba, 1),
        }

    for _, r in trips_pu.iterrows():
        key = f"{r['hail_type']}_PU_{r['month']}"
        profile["trips"][key] = int(r["trips_pu"])

    for _, r in trips_do.iterrows():
        key = f"{r['hail_type']}_DO_{r['month']}"
        profile["trips"][key] = int(r["trips_do"])

    # Mini trend chart
    trend_rows = []
    for _, r in trips_pu.iterrows():
        trend_rows.append(
            {"Month": r["month"], "Type": f"{r['hail_type']} PU", "Trips": int(r["trips_pu"])}
        )
    for _, r in trips_do.iterrows():
        trend_rows.append(
            {"Month": r["month"], "Type": f"{r['hail_type']} DO", "Trips": int(r["trips_do"])}
        )

    if trend_rows:
        trend_df = pd.DataFrame(trend_rows)
        trend_fig = px.bar(
            trend_df,
            x="Month",
            y="Trips",
            color="Type",
            barmode="group",
            title=f"Trip Trends: {nhood}",
            height=280,
        )
        trend_fig.update_layout(
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            font_color="#e0e0e0",
            margin=dict(l=0, r=0, t=40, b=0),
            legend=dict(orientation="h", y=-0.2),
        )
        trend_fig.update_yaxes(gridcolor="rgba(255,255,255,0.1)")
        profile["trend_fig"] = trend_fig

    return profile

def get_trip_stats_df(con, hail_type, month, metric):
    if metric == "pu":
        table, col, alias = "trip_counts_pu", "trips_pu", "Pickups"
    else:
        table, col, alias = "trip_counts_do", "trips_do", "Drop-offs"

    return con.sql(f"""
        SELECT n.nhood AS Neighborhood, t.{col} AS "{alias}"
        FROM {table} t
        JOIN neighborhoods n ON t.nhood = n.nhood
        WHERE t.hail_type = '{hail_type}' AND t.month = '{month}'
        ORDER BY t.{col} DESC
        LIMIT 10
    """).df()

def get_download_csv(con, month, hail_types, nhood=None):
    ht_filter = ", ".join(f"'{h}'" for h in hail_types) if hail_types else "'Street','App'"
    nhood_clause = f"AND n.nhood = '{nhood}'" if nhood else ""

    pu = con.sql(f"""
        SELECT n.nhood, t.hail_type, t.month, t.trips_pu,
               nd.total_pop, nd.white_pct, nd.black_pct, nd.asian_pct
        FROM trip_counts_pu t
        JOIN neighborhoods n ON t.nhood = n.nhood
        JOIN nhood_demographics nd ON n.nhood = nd.nhood
        WHERE t.month = '{month}'
          AND t.hail_type IN ({ht_filter})
          {nhood_clause}
        ORDER BY t.trips_pu DESC
    """).df()

    do = con.sql(f"""
        SELECT n.nhood, t.hail_type, t.month, t.trips_do
        FROM trip_counts_do t
        JOIN neighborhoods n ON t.nhood = n.nhood
        WHERE t.month = '{month}'
          AND t.hail_type IN ({ht_filter})
          {nhood_clause}
    """).df()

    merged = pd.merge(
        pu,
        do[["nhood", "hail_type", "month", "trips_do"]],
        on=["nhood", "hail_type", "month"],
        how="outer",
    )
    return merged.fillna(0)

def build_comparison_map(con, geojson, hail_type, metric, month_a, month_b):
    if metric == "pu":
        table, col = "trip_counts_pu", "trips_pu"
        label = "Pickups"
    else:
        table, col = "trip_counts_do", "trips_do"
        label = "Drop-offs"

    df = con.sql(f"""
        WITH a AS (
            SELECT nhood, {col} AS trips_a
            FROM {table}
            WHERE hail_type = '{hail_type}' AND month = '{month_a}'
        ),
        b AS (
            SELECT nhood, {col} AS trips_b
            FROM {table}
            WHERE hail_type = '{hail_type}' AND month = '{month_b}'
        )
        SELECT n.nhood,
               COALESCE(b.trips_b, 0) - COALESCE(a.trips_a, 0) AS diff
        FROM neighborhoods n
        LEFT JOIN a ON n.nhood = a.nhood
        LEFT JOIN b ON n.nhood = b.nhood
    """).df()

    max_abs = max(abs(df["diff"].min()), abs(df["diff"].max()), 1)

    fig = px.choropleth_mapbox(
        df,
        geojson=geojson,
        locations="nhood",
        featureidkey="properties.nhood",
        color="diff",
        color_continuous_scale="RdBu",
        range_color=[-max_abs, max_abs],
        color_continuous_midpoint=0,
        mapbox_style=_MAP_STYLE,
        center=_MAP_CENTER,
        zoom=_MAP_ZOOM,
        opacity=0.75,
        title=f"{hail_type} {label}: {month_b} vs {month_a}",
    )
    fig.update_traces(
        customdata=df[["nhood", "diff"]].values,
        hovertemplate=(
            "<b>%{customdata[0]}</b><br>"
            "Change: %{customdata[1]:+d} trips<extra></extra>"
        ),
    )
    fig.update_layout(
        margin=_MAP_MARGIN,
        height=_MAP_HEIGHT,
        coloraxis_colorbar=dict(title="Change", thickness=15, len=0.6),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font_color="#e0e0e0",
    )
    return fig
