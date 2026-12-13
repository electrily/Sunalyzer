// Chart IDs
let gChartConsumption = null
let gChartUsage = null
let gChartDashboard = null
let gChartHistoryDetailsProduced = null
let gChartHistoryDetailsConsumed = null
let gChartHistoryHighRes = null
let gChartHistoryDetailsBattery = null

// Colors
const FILL_OPACITY = "20";

const COLOR_PRODUCTION_FED_IN = "#2980b9";
const COLOR_PRODUCTION_FED_IN_FILL = COLOR_PRODUCTION_FED_IN + FILL_OPACITY;

const COLOR_PRODUCTION_SELF_CONSUMED = "#27ae60";
const COLOR_PRODUCTION_SELF_CONSUMED_FILL = COLOR_PRODUCTION_SELF_CONSUMED + FILL_OPACITY;

const COLOR_CONSUMED_FROM_GRID = "#8e44ad";
const COLOR_CONSUMED_FROM_GRID_FILL = COLOR_CONSUMED_FROM_GRID + FILL_OPACITY;

const COLOR_CONSUMED_FROM_PV = "#e67e22";

const COLOR_PRODUCED = "#f1c40f";
const COLOR_CONSUMED = "#d35400";


// Utility function to beautify the given date
function utilBeautifyDate(date) {
    if (date.length == 10) {
        // Must be a day
        let day = date.slice(8);
        return parseInt(day).toString() + ".";
    }
    else if (date.length == 7) {
        // Must be a month
        let month = date.slice(5);
        return getMonthName(parseInt(month) - 1);
    }
    else {
        // Must be a year
        return date;
    }
}

// Creates a chart showing the consumption distribution
function createConsumptionChart(canvasId, gridPercentage, pvPercentage) {
    var xValues = [getChartString("chart_from_grid"), getChartString("chart_from_pv")];
    var yValues = [gridPercentage, pvPercentage];
    var barColors = [
        COLOR_CONSUMED_FROM_GRID,
        COLOR_CONSUMED_FROM_PV
    ];
    if (gChartConsumption != null) gChartConsumption.destroy();
    gChartConsumption = new Chart(canvasId, {
        type: "doughnut",
        data: {
            labels: xValues,
            datasets: [{
                backgroundColor: barColors,
                data: yValues
            }]
        },
        options: {
            rotation: 180,
            maintainAspectRatio: false,
            title: {
                display: false
            },
            plugins: {
                labels: {
                    // render 'label', 'value', 'percentage', 'image' or custom function, default is 'percentage'
                    render: 'percentage',
                    fontSize: 16,
                    fontColor: '#ffffff',
                    textShadow: true
                }
            }
        }
    });
}

// Creates a chart showing the power consumption distribution
function createUsageChart(canvasId, fedInPercentage, selfPercentage) {
    var xValues = [getChartString("chart_fed_in"), getChartString("chart_self_consumed")];
    var yValues = [fedInPercentage, selfPercentage];
    var barColors = [
        COLOR_PRODUCTION_FED_IN,
        COLOR_PRODUCTION_SELF_CONSUMED
    ];
    if (gChartUsage != null) gChartUsage.destroy();
    gChartUsage = new Chart(canvasId, {
        type: "doughnut",
        data: {
            labels: xValues,
            datasets: [{
                backgroundColor: barColors,
                data: yValues
            }]
        },
        options: {
            rotation: 180,
            maintainAspectRatio: false,
            title: {
                display: false
            },
            plugins: {
                labels: {
                    // render 'label', 'value', 'percentage', 'image' or custom function, default is 'percentage'
                    render: 'percentage',
                    fontSize: 16,
                    fontColor: '#ffffff',
                    textShadow: true
                }
            }
        }
    });
}

// Creates a chart for the dashboard view
function createDashboardChart(canvasId, data) {
    // real_time rows (newest first): [ID, time, produced, consumed, fed_in,
    // battery_kw?, soc?]
    const rows = [];
    for (let index = data.length - 1; index >= 0; index--)
        rows.push(data[index].slice(1));
    gChartDashboard = updatePowerChart(gChartDashboard, canvasId, rows);
}

// Creates a chart for the history daily/high res view
function createHighResChart(canvasId, data) {
    // high_res rows: [time, produced, consumed, fed_in, battery_kw?, soc?]
    gChartHistoryHighRes = updatePowerChart(gChartHistoryHighRes, canvasId, data);
}

const COLOR_BATTERY = '#d68910';
const COLOR_BATTERY_FILL = 'rgba(214, 137, 16, 0.15)';
const COLOR_SOC = '#7f8c8d';

// Shared builder for the power-over-time charts.
// rows: [time, produced_kw, consumed_kw, fed_in_kw, battery_kw?, soc?]
// battery_kw: + charging / - discharging. Battery series are shown only
// when at least one row has battery data. Returns the (new or updated) chart.
function updatePowerChart(chart, canvasId, rows) {
    const labels = [];
    const series = [[], [], [], [], []];
    let hasBattery = false;
    let max = 0.0;
    let min = 0.0;
    for (const row of rows) {
        labels.push(row[0]);
        for (let i = 0; i < 3; ++i) {
            const value = row[1 + i] * 1000.0;
            series[i].push(value);
            if (value > max) max = value;
        }
        const battery = row.length > 4 ? row[4] : null;
        const soc = row.length > 5 ? row[5] : null;
        if (battery != null) {
            hasBattery = true;
            const value = battery * 1000.0;
            series[3].push(value);
            if (value > max) max = value;
            if (value < min) min = value;
        } else {
            series[3].push(null);
        }
        series[4].push(soc);
    }
    max = (Math.ceil(max) + 100) - (Math.ceil(max) % 100);
    min = min < 0 ? -((Math.ceil(-min) + 100) - (Math.ceil(-min) % 100)) : 0.0;

    if (chart != null) {
        chart.data.labels = labels;
        for (let i = 0; i < 5; ++i) chart.data.datasets[i].data = series[i];
        chart.data.datasets[3].noData = !hasBattery;
        chart.data.datasets[4].noData = !hasBattery;
        chart.data.datasets[3].hidden = !hasBattery;
        chart.data.datasets[4].hidden = !hasBattery;
        chart.options.scales.y.max = max;
        chart.options.scales.y.min = min;
        chart.options.scales.y1.display = hasBattery;
        chart.update();
        return chart;
    }

    const datasets = [{
        label: getChartString("chart_produced_w"),
        data: series[0],
        fill: true,
        borderColor: COLOR_PRODUCTION_SELF_CONSUMED,
        backgroundColor: COLOR_PRODUCTION_SELF_CONSUMED_FILL,
        borderWidth: 2
    },
    {
        label: getChartString("chart_consumed_w"),
        data: series[1],
        fill: true,
        borderColor: COLOR_CONSUMED_FROM_GRID,
        backgroundColor: COLOR_CONSUMED_FROM_GRID_FILL,
        borderWidth: 2
    },
    {
        label: getChartString("chart_fed_in_w"),
        data: series[2],
        fill: true,
        borderColor: COLOR_PRODUCTION_FED_IN,
        backgroundColor: COLOR_PRODUCTION_FED_IN_FILL,
        borderWidth: 2
    },
    {
        label: getChartString("chart_battery_w"),
        data: series[3],
        fill: 'origin',
        borderColor: COLOR_BATTERY,
        backgroundColor: COLOR_BATTERY_FILL,
        borderWidth: 2,
        hidden: !hasBattery,
        noData: !hasBattery
    },
    {
        label: getChartString("chart_battery_soc"),
        data: series[4],
        fill: false,
        borderColor: COLOR_SOC,
        borderDash: [4, 4],
        borderWidth: 1.5,
        yAxisID: 'y1',
        hidden: !hasBattery,
        noData: !hasBattery
    }];

    return new Chart(canvasId, {
        type: "line",
        responsive: true,
        data: { labels: labels, datasets: datasets },
        options: {
            maintainAspectRatio: false,
            title: {
                display: false
            },
            elements: {
                point: {
                    radius: 0
                }
            },
            interaction: {
                mode: 'index',
                intersect: false
            },
            scales: {
                y: {
                    min: min,
                    max: max,
                    title: {
                        display: true,
                        text: 'Watt'
                    }
                },
                y1: {
                    display: hasBattery,
                    position: 'right',
                    min: 0,
                    max: 100,
                    grid: { drawOnChartArea: false },
                    title: {
                        display: true,
                        text: '%'
                    }
                }
            },
            locale: getLocale(),
            plugins: {
                legend: {
                    labels: {
                        // Hide battery entries when there is no battery data
                        filter: (item, data) => !data.datasets[item.datasetIndex].noData
                    }
                },
                zoom: {
                    zoom: {
                        wheel: {
                            enabled: true
                        },
                        pinch: {
                            enabled: true
                        },
                        mode: 'x',
                    },
                    pan: {
                        enabled: true,
                        mode: 'x',
                    }
                },
                tooltip: {
                    filter: (item) => item.parsed.y != null && !item.dataset.noData,
                    callbacks: {
                        label: function(context) {
                            const valueName = context.dataset.label;
                            const value = Math.round(context.parsed.y);
                            if (context.dataset.yAxisID === 'y1')
                                return valueName + ": " + value + " %";
                            if (context.datasetIndex === 3) {
                                const state = value > 0 ? getChartString("battery_charging")
                                    : (value < 0 ? getChartString("battery_discharging")
                                        : getChartString("battery_idle"));
                                return valueName + " (" + state + "): " + Math.abs(value) + " W";
                            }
                            return valueName + ": " + Math.floor(context.parsed.y) + " W";
                        },
                    }
                },
            }
        }
    });
}

// Creates a chart showing history details
function createHistoryDetailsChartProduction(canvasId, data) {

    const labels = [];
    const chart_data = {
        labels: labels,
        datasets: [{
            label: getChartString("chart_produced_self_kwh"),
            data: [],
            borderColor: COLOR_PRODUCTION_SELF_CONSUMED,
            backgroundColor: COLOR_PRODUCTION_SELF_CONSUMED,
            borderWidth: 0,
            stack: 'Stack 0'
        },
        {
            label: getChartString("chart_produced_grid_kwh"),
            data: [],
            borderColor: COLOR_PRODUCTION_FED_IN,
            backgroundColor: COLOR_PRODUCTION_FED_IN,
            borderWidth: 0,
            stack: 'Stack 0'
        }]
    };

    for (index = 0; index < data.length; index++) {
        labels.push(utilBeautifyDate(data[index]["date"])); // Element 1 = time
        chart_data.datasets[0].data.push(data[index]["produced_self"]);
        chart_data.datasets[1].data.push(data[index]["produced_feed_in"]);
    }

    if (gChartHistoryDetailsProduced != null) gChartHistoryDetailsProduced.destroy();
    gChartHistoryDetailsProduced = new Chart(canvasId, {
        type: "bar",
        responsive: true,
        data: chart_data,
        options: {
            maintainAspectRatio: false,
            title: {
                display: false
            },
            plugins: {
                labels: false,
                tooltip: {
                    callbacks: {
                        afterTitle: function() {
                            window.total = 0;
                        },
                        label: function(context) {
                            var valueName = context.dataset.label;   
                            var value = Math.floor(context.parsed.y);
                            window.total += value;
                            return valueName + ": " + value + " kWh";
                        },
                        footer: function() {
                            return getChartString("chart_total") + ": " + window.total + " kWh";
                        }
                    }
                },
            },
            tooltips: {
                enabled: true,
                mode: 'label'
            },
            interaction: {
                mode: 'index',
                intersect: false
            },
            locale: getLocale(),
            scales: {
                x: {
                    stacked: true,
                },
                y: {
                    stacked: true,
                    title: {
                        display: true,
                        text: 'kWh'
                    }
                },
            }
        }
    });
}

// Creates a chart showing history details
function createHistoryDetailsChartConsumption(canvasId, data) {

    const labels = [];
    const chart_data = {
        labels: labels,
        datasets: [{
            label: getChartString("chart_consumed_pv_kwh"),
            data: [],
            borderColor: COLOR_CONSUMED_FROM_PV,
            backgroundColor: COLOR_CONSUMED_FROM_PV,
            borderWidth: 0,
            stack: 'Stack 0'
        },
        {
            label: getChartString("chart_consumed_grid_kwh"),
            data: [],
            borderColor: COLOR_CONSUMED_FROM_GRID,
            backgroundColor: COLOR_CONSUMED_FROM_GRID,
            borderWidth: 0,
            stack: 'Stack 0'
        }]
    };

    for (index = 0; index < data.length; index++) {
        labels.push(utilBeautifyDate(data[index]["date"])); // Element 1 = time
        chart_data.datasets[0].data.push(data[index]["consumed_from_pv"]);
        chart_data.datasets[1].data.push(data[index]["consumed_from_grid"]);
    }

    if (gChartHistoryDetailsConsumed != null) gChartHistoryDetailsConsumed.destroy();
    gChartHistoryDetailsConsumed = new Chart(canvasId, {
        type: "bar",
        responsive: true,
        data: chart_data,
        options: {
            maintainAspectRatio: false,
            title: {
                display: false
            },
            plugins: {
                labels: false,
                tooltip: {
                    callbacks: {
                        afterTitle: function() {
                            window.total = 0;
                        },
                        label: function(context) {
                            var valueName = context.dataset.label;   
                            var value = Math.floor(context.parsed.y);
                            window.total += value;
                            return valueName + ": " + value + " kWh";
                        },
                        footer: function() {
                            return getChartString("chart_total") + ": " + window.total + " kWh";
                        }
                    }
                },
            },
            interaction: {
                mode: 'index',
                intersect: false
            },
            locale: getLocale(),
            scales: {
                x: {
                    stacked: true,
                },
                y: {
                    stacked: true,
                    title: {
                        display: true,
                        text: 'kWh'
                    }
                }
            }
        }
    });
}

// Creates the history chart with battery charged / discharged per period.
// Returns false (and draws nothing) when no period has battery data.
function createHistoryDetailsChartBattery(canvasId, data) {
    const labels = [];
    const charged = [];
    const discharged = [];
    let hasData = false;
    for (const entry of data) {
        labels.push(utilBeautifyDate(entry["date"]));
        charged.push(entry["battery_charged"]);
        discharged.push(entry["battery_discharged"]);
        if (entry["battery_charged"] != null || entry["battery_discharged"] != null)
            hasData = true;
    }
    if (gChartHistoryDetailsBattery != null) {
        gChartHistoryDetailsBattery.destroy();
        gChartHistoryDetailsBattery = null;
    }
    if (!hasData) return false;

    gChartHistoryDetailsBattery = new Chart(canvasId, {
        type: "bar",
        responsive: true,
        data: {
            labels: labels,
            datasets: [{
                label: getChartString("chart_battery_charged"),
                data: charged,
                backgroundColor: COLOR_BATTERY,
                borderWidth: 0
            },
            {
                label: getChartString("chart_battery_discharged"),
                data: discharged,
                backgroundColor: '#c0392b',
                borderWidth: 0
            }]
        },
        options: {
            maintainAspectRatio: false,
            plugins: {
                labels: false,
                tooltip: {
                    callbacks: {
                        label: function(context) {
                            const value = context.parsed.y;
                            return context.dataset.label + ": " +
                                (value == null ? "-" : value.toFixed(1)) + " kWh";
                        }
                    }
                },
            },
            interaction: {
                mode: 'index',
                intersect: false
            },
            locale: getLocale(),
            scales: {
                y: {
                    beginAtZero: true,
                    title: {
                        display: true,
                        text: 'kWh'
                    }
                }
            }
        }
    });
    return true;
}

