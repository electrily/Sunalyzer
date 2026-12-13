var gAnimation;
var gInfoGraphicEnabled = false;
var gShowPvToGrid = false;
var gShowPvToHome = false;
var gShowGridToHome = false;
var gBatteryFlow = 0;  // 1 = charging (home -> battery), -1 = discharging, 0 = idle

window.onload = function start() {
    updateInfoGraphic(0, 0, 0);
    animateInfoGraphic();
 }

 function setInfoGraphicEnabled(enabled) {
    if(enabled) {
        if(!gInfoGraphicEnabled) {
            gInfoGraphicEnabled = true;
            gAnimation = setInterval(animateInfoGraphic, 1000);
        }
    }
    else {
        if(gInfoGraphicEnabled) {
            gInfoGraphicEnabled = false;
            clearInterval(gAnimation);
        }
    }
 }

 function animateInfoGraphic() {
    // PV to grid
    if (gShowPvToGrid) {
       animate("dot_pv_grid_1", 150);
       animate("dot_pv_grid_2", 100);
       animate("dot_pv_grid_3", 50);
       animate("dot_pv_grid_4", 0);
    }
    else {
       SVG('#dot_pv_grid_1').opacity(0.0);
       SVG('#dot_pv_grid_2').opacity(0.0);
       SVG('#dot_pv_grid_3').opacity(0.0);
       SVG('#dot_pv_grid_4').opacity(0.0);
       SVG('#txt_pv_grid').opacity(0.0);
    }

    // Grid to home
    if (gShowGridToHome) {
       animate("dot_grid_home_1", 0);
       animate("dot_grid_home_2", 50);
       animate("dot_grid_home_3", 100);
       animate("dot_grid_home_4", 150);
    }
    else {
       SVG('#dot_grid_home_1').opacity(0.0);
       SVG('#dot_grid_home_2').opacity(0.0);
       SVG('#dot_grid_home_3').opacity(0.0);
       SVG('#dot_grid_home_4').opacity(0.0);
       SVG('#txt_grid_home').opacity(0.0);
    }

    // Home <-> battery
    if (gBatteryFlow > 0) {
       animate("dot_home_batt_1", 0);
       animate("dot_home_batt_2", 75);
       animate("dot_home_batt_3", 150);
    }
    else if (gBatteryFlow < 0) {
       animate("dot_home_batt_3", 0);
       animate("dot_home_batt_2", 75);
       animate("dot_home_batt_1", 150);
    }
    else {
       SVG('#dot_home_batt_1').opacity(0.0);
       SVG('#dot_home_batt_2').opacity(0.0);
       SVG('#dot_home_batt_3').opacity(0.0);
    }

    // PV to home
    if (gShowPvToHome) {
       animate("dot_pv_home_1", 0);
       animate("dot_pv_home_2", 50);
       animate("dot_pv_home_3", 100);
       animate("dot_pv_home_4", 150);
    }
    else {
       SVG('#dot_pv_home_1').opacity(0.0);
       SVG('#dot_pv_home_2').opacity(0.0);
       SVG('#dot_pv_home_3').opacity(0.0);
       SVG('#dot_pv_home_4').opacity(0.0);
       SVG('#txt_pv_home').opacity(0.0);
    }
 }

 function animate(name, delay) {
    SVG('#' + name).opacity(0.3).delay(delay).animate(40).opacity(1.0).animate(400).opacity(0.3);
 }


 function updateInfoGraphic(generatedWh, gridConsumptionWh, fedInWh) {
    // PV to grid
    if (fedInWh > 0) {
       gShowPvToGrid = true;
       SVG('#txt_pv_grid').opacity(1.0);
       document.getElementById('txt_pv_grid').textContent = fedInWh.toString() + " W";
    }
    else {
       gShowPvToGrid = false;
    }

    // Grid to home
    if (gridConsumptionWh > 0) {
       gShowGridToHome = true;
       SVG('#txt_grid_home').opacity(1.0);
       document.getElementById('txt_grid_home').textContent = gridConsumptionWh.toString() + " W";
    }
    else {
       gShowGridToHome = false;
    }

    // PV to home
    let pvConsumptionWh = generatedWh - fedInWh;
    if (pvConsumptionWh > 0) {
       gShowPvToHome = true;
       SVG('#txt_pv_home').opacity(1.0);
       document.getElementById('txt_pv_home').textContent = pvConsumptionWh.toString() + " W";
    }
    else {
       gShowPvToHome = false;
    }
 }


 // Battery node. batteryW: + charging / - discharging; soc in %.
 // hasBattery false hides the node.
 function updateInfoGraphicBattery(hasBattery, batteryW, soc) {
    const node = document.getElementById('battery_node');
    if (!hasBattery) {
       node.style.display = 'none';
       gBatteryFlow = 0;
       return;
    }
    node.style.display = '';

    const level = Math.max(0, Math.min(100, soc ?? 0));
    const fullHeight = 13.2;
    const height = fullHeight * level / 100.0;
    const bar = document.getElementById('batt_level');
    bar.setAttribute('height', height.toFixed(2));
    bar.setAttribute('y', (60.2 - 0.4 - height).toFixed(2));
    bar.style.fill = level < 20 ? '#e74c3c' : (level < 50 ? '#f39c12' : '#27ae60');
    document.getElementById('txt_batt_soc').textContent = Math.round(level) + '%';

    const power = Math.round(batteryW ?? 0);
    const text = document.getElementById('txt_batt_power');
    if (power > 20) {
       gBatteryFlow = 1;
       text.textContent = power + ' W';
       text.style.fill = '#27ae60';
    }
    else if (power < -20) {
       gBatteryFlow = -1;
       text.textContent = (-power) + ' W';
       text.style.fill = '#c0392b';
    }
    else {
       gBatteryFlow = 0;
       text.textContent = '';
    }
    for (const i of [1, 2, 3])
       document.getElementById('dot_home_batt_' + i).style.fill =
          gBatteryFlow < 0 ? '#c0392b' : '#27ae60';
 }
