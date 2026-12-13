// Dashboard "Current" power flow graphic.
//
// Solar panels, grid, battery and house all connect through the inverter:
//
//                 Solar
//                   |
//      Grid ---- Inverter ---- House
//               /   |
//      Generator  Battery
//
// Off-grid there is no grid; a generator (device: generator: true) then
// takes the grid's place on the left. Without a grid meter the grid
// connection shows "no meter" instead of a (wrong) zero.
//
// Each connection shows a faint line. While power flows, dots run along it
// in the direction of the flow, in the connection's colour, with the power
// in watts next to it.

var gAnimation;
var gInfoGraphicEnabled = false;

// Flows below this are treated as zero (sensor noise).
const IG_THRESHOLD_W = 20;
const IG_DOTS = 4;

// Connections: 'from' and 'to' are the line's end points next to the two
// nodes; a positive direction means power flows from -> to.
const IG_LINKS = {
    pv:      { from: [45, 19],   to: [45, 34.5], label: [48, 28],      anchor: 'start' },
    grid:    { from: [19, 43],   to: [35.5, 43], label: [27.25, 39.6], anchor: 'middle' },
    house:   { from: [54.5, 43], to: [71, 43],   label: [62.75, 39.6], anchor: 'middle' },
    battery: { from: [45, 51.5], to: [45, 69],   label: [48, 61.5],    anchor: 'start' },
    // Moved by placeGenerator(): left slot off-grid, bottom-left otherwise
    generator: { from: [19, 43], to: [35.5, 43], label: [27.25, 39.6],   anchor: 'middle' },
};

// Generator positions: icon centre plus its connection to the inverter.
const IG_GENERATOR_SLOTS = {
    left:   { center: [9.5, 43], from: [18, 43],     to: [35.5, 43],   label: [27.25, 39.6], anchor: 'middle' },
    bottom: { center: [11, 79],  from: [17.2, 73.2], to: [36.2, 51.6], label: [24.6, 60.5], anchor: 'end' },
};

const IG_COLORS = {
    pv: '#e67e22',             // solar -> inverter
    grid_import: '#8e44ad',    // grid -> inverter
    grid_export: '#2980b9',    // inverter -> grid
    house: '#16a085',          // inverter -> house
    battery_charge: '#27ae60', // inverter -> battery
    battery_discharge: '#c0392b', // battery -> inverter
    generator: '#9a7d0a',      // generator -> inverter
};

// Current direction per connection: 1 = from -> to, -1 = to -> from, 0 = none
var gFlowDirection = { pv: 0, grid: 0, house: 0, battery: 0, generator: 0 };

window.onload = function start() {
    createFlowElements();
    updateInfoGraphic({});
    animateInfoGraphic();
}

function setInfoGraphicEnabled(enabled) {
    if (enabled) {
        if (!gInfoGraphicEnabled) {
            gInfoGraphicEnabled = true;
            gAnimation = setInterval(animateInfoGraphic, 1000);
        }
    }
    else {
        if (gInfoGraphicEnabled) {
            gInfoGraphicEnabled = false;
            clearInterval(gAnimation);
        }
    }
}

// Creates line, dots and label for each connection (once).
function createFlowElements() {
    const ns = 'http://www.w3.org/2000/svg';
    const container = document.getElementById('ig_flows');
    if (!container || container.childElementCount > 0) return;
    for (const [name, link] of Object.entries(IG_LINKS)) {
        const group = document.createElementNS(ns, 'g');
        group.setAttribute('id', 'ig_link_' + name);

        const line = document.createElementNS(ns, 'line');
        line.setAttribute('x1', link.from[0]);
        line.setAttribute('y1', link.from[1]);
        line.setAttribute('x2', link.to[0]);
        line.setAttribute('y2', link.to[1]);
        line.setAttribute('style', 'stroke:#dfe6e9;stroke-width:0.9;stroke-linecap:round');
        group.appendChild(line);

        for (let i = 0; i < IG_DOTS; i++) {
            const t = (i + 0.5) / IG_DOTS;
            const dot = document.createElementNS(ns, 'circle');
            dot.setAttribute('id', 'ig_' + name + '_dot_' + i);
            dot.setAttribute('cx', link.from[0] + (link.to[0] - link.from[0]) * t);
            dot.setAttribute('cy', link.from[1] + (link.to[1] - link.from[1]) * t);
            dot.setAttribute('r', 1.5);
            dot.setAttribute('opacity', 0);  // attribute, so svg.js can animate it
            group.appendChild(dot);
        }

        const text = document.createElementNS(ns, 'text');
        text.setAttribute('id', 'ig_' + name + '_txt');
        text.setAttribute('x', link.label[0]);
        text.setAttribute('y', link.label[1]);
        text.setAttribute('style', 'font-size:3.8px;font-family:sans-serif;text-anchor:' + link.anchor);
        group.appendChild(text);

        container.appendChild(group);
    }
}

function animateInfoGraphic() {
    // Pulse the inverter alert while a fault or warning is active
    if (gInverterAlert)
        SVG('#ig_inverter_alert').opacity(1.0).animate(450).opacity(0.35).animate(450).opacity(1.0);

    for (const name of Object.keys(IG_LINKS)) {
        const direction = gFlowDirection[name];
        for (let i = 0; i < IG_DOTS; i++) {
            const id = 'ig_' + name + '_dot_' + i;
            if (direction === 0) {
                SVG('#' + id).opacity(0.0);
            } else {
                // Light the dots one after another in the flow direction
                const step = direction > 0 ? i : IG_DOTS - 1 - i;
                animate(id, step * 60);
            }
        }
    }
}

// Fault / warning alert on the inverter: 'fault' (red), 'warning' (amber)
// or null (hidden).
var gInverterAlert = null;

function setInverterAlert(status) {
    gInverterAlert = status;
    const alert = document.getElementById('ig_inverter_alert');
    const body = document.getElementById('ig_inverter_body');
    if (!alert || !body) return;
    if (!status) {
        alert.style.display = 'none';
        body.style.stroke = 'none';
        return;
    }
    const color = status === 'fault' ? '#c0392b' : '#e67e22';
    alert.style.display = '';
    document.getElementById('ig_inverter_alert_dot').style.fill = color;
    body.style.stroke = color;
    body.style.strokeWidth = '1.2';
}

function animate(name, delay) {
    SVG('#' + name).opacity(0.25).delay(delay).animate(40).opacity(1.0).animate(400).opacity(0.25);
}

// Sets one connection's direction, colour and label.
function setFlow(name, direction, watts, color) {
    gFlowDirection[name] = direction;
    const text = document.getElementById('ig_' + name + '_txt');
    if (direction === 0) {
        text.textContent = '';
        return;
    }
    text.textContent = numFormat(Math.round(watts), 0) + ' W';
    text.style.fill = color;
    for (let i = 0; i < IG_DOTS; i++)
        document.getElementById('ig_' + name + '_dot_' + i).style.fill = color;
}

// Moves a connection's line, dots and label (used for the generator).
function placeLink(name, slot) {
    const link = IG_LINKS[name];
    link.from = slot.from; link.to = slot.to; link.label = slot.label; link.anchor = slot.anchor;
    const group = document.getElementById('ig_link_' + name);
    const line = group.querySelector('line');
    line.setAttribute('x1', slot.from[0]); line.setAttribute('y1', slot.from[1]);
    line.setAttribute('x2', slot.to[0]);   line.setAttribute('y2', slot.to[1]);
    for (let i = 0; i < IG_DOTS; i++) {
        const t = (i + 0.5) / IG_DOTS;
        const dot = document.getElementById('ig_' + name + '_dot_' + i);
        dot.setAttribute('cx', slot.from[0] + (slot.to[0] - slot.from[0]) * t);
        dot.setAttribute('cy', slot.from[1] + (slot.to[1] - slot.from[1]) * t);
    }
    const text = document.getElementById('ig_' + name + '_txt');
    text.setAttribute('x', slot.label[0]); text.setAttribute('y', slot.label[1]);
    text.style.textAnchor = slot.anchor;
}

function setVisible(id, visible) {
    const element = document.getElementById(id);
    if (element) element.style.display = visible ? '' : 'none';
}

// Updates the graphic from the 'current' query result (see main.js).
function updateInfoGraphic(stats) {
    createFlowElements();
    const offGrid = stats["system"] === "off_grid";
    const hasMeter = stats["has_grid_meter"] !== false;
    const hasGenerator = !!stats["has_generator"];
    const generator = stats["generator_power_w"] || 0;

    // Off-grid: no grid. A generator takes the grid's place on the left;
    // alongside a grid it sits bottom-left.
    setVisible('ig_node_grid', !offGrid);
    setVisible('ig_link_grid', !offGrid);
    setVisible('ig_node_generator', hasGenerator);
    setVisible('ig_link_generator', hasGenerator);
    const generatorSlot = offGrid ? IG_GENERATOR_SLOTS.left : IG_GENERATOR_SLOTS.bottom;
    if (hasGenerator) {
        placeLink('generator', generatorSlot);
        document.getElementById('ig_node_generator').setAttribute('transform',
            'translate(' + generatorSlot.center[0] + ',' + generatorSlot.center[1] + ')');
    }
    setFlow('generator', hasGenerator && generator > IG_THRESHOLD_W ? 1 : 0,
        generator, IG_COLORS.generator);

    // Without a grid meter the grid values are unknown, not zero
    const note = document.getElementById('dash_no_meter_note');
    if (note) note.style.display = (!offGrid && !hasMeter) ? '' : 'none';
    const pv = stats["currently_produced_w"] || 0;
    const gridImport = stats["currently_consumed_grid_w"] || 0;
    const gridExport = stats["currently_fed_in_w"] || 0;
    const load = stats["currently_consumed_total_w"] || 0;
    const hasBattery = !!stats["has_battery"];
    const battery = stats["battery_power_w"] || 0;   // + charging

    // Solar -> inverter
    setFlow('pv', pv > IG_THRESHOLD_W ? 1 : 0, pv, IG_COLORS.pv);

    // Grid <-> inverter
    if (offGrid)
        setFlow('grid', 0, 0, null);
    else if (!hasMeter)
        setNoMeter();
    else if (gridImport > IG_THRESHOLD_W)
        setFlow('grid', 1, gridImport, IG_COLORS.grid_import);
    else if (gridExport > IG_THRESHOLD_W)
        setFlow('grid', -1, gridExport, IG_COLORS.grid_export);
    else
        setFlow('grid', 0, 0, null);

    // Inverter -> house
    setFlow('house', load > IG_THRESHOLD_W ? 1 : 0, load, IG_COLORS.house);

    // Inverter <-> battery
    updateBatteryNode(hasBattery, battery, stats["battery_soc_percent"],
        hasGenerator && generatorSlot === IG_GENERATOR_SLOTS.bottom);
    if (hasBattery && battery > IG_THRESHOLD_W)
        setFlow('battery', 1, battery, IG_COLORS.battery_charge);
    else if (hasBattery && battery < -IG_THRESHOLD_W)
        setFlow('battery', -1, -battery, IG_COLORS.battery_discharge);
    else
        setFlow('battery', 0, 0, null);
}

// Grid connection without a meter: grey "no meter" label, no flow.
function setNoMeter() {
    gFlowDirection['grid'] = 0;
    const text = document.getElementById('ig_grid_txt');
    text.textContent = getChartString('ig_no_meter');
    text.style.fill = '#95a5a6';
}

// Shows/hides the battery and its connection, and fills in SoC and state.
// Without anything in the bottom row (battery or bottom-left generator)
// the graphic is cropped to the top three rows.
function updateBatteryNode(hasBattery, batteryW, soc, bottomGenerator) {
    const node = document.getElementById('battery_node');
    const link = document.getElementById('ig_link_battery');
    const svg = document.getElementById('svg5');
    node.style.display = hasBattery ? '' : 'none';
    if (link) link.style.display = hasBattery ? '' : 'none';
    svg.setAttribute('viewBox', (hasBattery || bottomGenerator) ? '0 0 90 90' : '0 0 90 53');
    if (!hasBattery) return;

    const level = Math.max(0, Math.min(100, soc ?? 0));
    const bar = document.getElementById('batt_level');
    bar.setAttribute('width', (13.4 * level / 100.0).toFixed(2));
    bar.style.fill = level < 20 ? '#e74c3c' : (level < 50 ? '#f39c12' : '#27ae60');
    document.getElementById('txt_batt_soc').textContent = Math.round(level) + '%';

    let state = 'battery_idle';
    if (batteryW > IG_THRESHOLD_W) state = 'battery_charging';
    else if (batteryW < -IG_THRESHOLD_W) state = 'battery_discharging';
    document.getElementById('txt_batt_state').textContent = getChartString(state);
}
