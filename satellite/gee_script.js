// Saakshya: paste into https://code.earthengine.google.com and press Run
// Rough box along the Sina river, Madha taluka. Adjust after viewing the map.
var AOI = ee.Geometry.Rectangle([75.45, 17.85, 75.85, 18.15]);

// Replace with your parcels from geojson.io: [longitude, latitude] corners
function plot(id, lon, lat, r) {
  return ee.Feature(ee.Geometry.Point([lon, lat]).buffer(r).bounds(), {parcel_id: id});
}
var PARCELS = ee.FeatureCollection([
  plot('P1', 75.613444, 17.937779, 50),
  plot('P2', 75.6278040251856, 17.946404136698135, 50),
  plot('P3', 75.606320, 17.943413, 8)
]);

var s1 = ee.ImageCollection('COPERNICUS/S1_GRD').filterBounds(AOI)
  .filter(ee.Filter.eq('instrumentMode', 'IW'))
  .filter(ee.Filter.listContains('transmitterReceiverPolarisation', 'VV'));
var beforeCol = s1.filterDate('2025-08-01', '2025-09-10');
var afterCol = s1.filterDate('2025-09-22', '2025-10-06');

function info(img) {
  return ee.Feature(null, {date: img.date().format('YYYY-MM-dd'),
    pass: img.get('orbitProperties_pass'), orbit: img.get('relativeOrbitNumber_start')});
}
print('Before scenes', beforeCol.map(info));
print('After scenes', afterCol.map(info));  // use the same orbit in both if possible

// Smooth to reduce radar speckle
var before = beforeCol.select('VV').median().focal_median(30, 'circle', 'meters');
var after = afterCol.select('VV').min().focal_median(30, 'circle', 'meters');

var water = ee.Image('JRC/GSW1_4/GlobalSurfaceWater').select('occurrence').unmask(0);
// Thresholds are starting values: check them against the map
var flood = after.lt(-16).and(after.subtract(before).lt(-3))
  .and(water.lt(50)).rename('flood');

Map.centerObject(AOI, 12);
Map.addLayer(before.clip(AOI), {min: -25, max: 0}, 'Radar before');
Map.addLayer(after.clip(AOI), {min: -25, max: 0}, 'Radar after');
Map.addLayer(flood.selfMask().clip(AOI), {palette: ['0000ff']}, 'Flood mask');
Map.addLayer(PARCELS, {color: 'red'}, 'Parcels');

// Share of each parcel flagged as flooded
var floodStats = flood.reduceRegions({collection: PARCELS, reducer: ee.Reducer.mean(), scale: 10});
Export.table.toDrive({collection: floodStats, description: 'flood_by_parcel',
  fileFormat: 'CSV', selectors: ['parcel_id', 'mean']});

// NDVI per parcel per date; cloudy dates come out blank (a real gap)
var ndvi = ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED')
  .filterBounds(AOI).filterDate('2025-06-01', '2026-01-31')
  .map(function (img) {
    var scl = img.select('SCL');
    var clear = scl.eq(4).or(scl.eq(5)).or(scl.eq(6));
    return img.normalizedDifference(['B8', 'B4']).rename('ndvi')
      .updateMask(clear).copyProperties(img, ['system:time_start']);
  });
var series = ndvi.map(function (img) {
  return img.reduceRegions({collection: PARCELS,
      reducer: ee.Reducer.mean().setOutputs(['ndvi']), scale: 10})
    .map(function (f) { return f.set('date', img.date().format('YYYY-MM-dd')); });
}).flatten();
Export.table.toDrive({collection: series, description: 'ndvi_by_parcel',
  fileFormat: 'CSV', selectors: ['parcel_id', 'date', 'ndvi']});

function list(col) {
  return col.map(function (i) {
    return i.set('label', i.date().format('YYYY-MM-dd')
      .cat(' orbit ').cat(ee.Number(i.get('relativeOrbitNumber_start')).format('%d')));
  }).aggregate_array('label');
}
print('BEFORE', list(beforeCol));
print('AFTER', list(afterCol));
print('Flooded hectares', flood.multiply(ee.Image.pixelArea()).reduceRegion(
  {reducer: ee.Reducer.sum(), geometry: AOI, scale: 30, maxPixels: 1e9})
  .getNumber('flood').divide(10000));

Map.layers().get(0).setShown(false);
Map.layers().get(1).setShown(false);
Map.addLayer(flood.selfMask().clip(AOI), {palette: ['00ffff']}, 'Flood CHECK');