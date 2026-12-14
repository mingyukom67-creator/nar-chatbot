/* Small grid marker clusterer for NAVER Maps API v3 (written for this project; same idea as navermaps
 * MarkerClustering.js: markers falling in the same gridSize x gridSize pixel cell are drawn as one count bubble).
 *   var c = new GridClusterer({ map: map, gridSize: 60, maxZoom: 15 });
 *   c.setMarkers(arrayOfNaverMarkers);   // markers must NOT be attached to the map themselves
 * Above maxZoom every marker is shown on its own. Clicking a bubble zooms into its members.
 */
(function () {
  "use strict";
  function GridClusterer(opt) {
    this.map = opt.map;
    this.gridSize = opt.gridSize || 60;
    this.maxZoom = opt.maxZoom == null ? 15 : opt.maxZoom;
    this.markers = [];
    this.bubbles = [];
    var self = this;
    naver.maps.Event.addListener(this.map, "idle", function () { self.redraw(); });
  }
  GridClusterer.prototype.setMarkers = function (ms) {
    this.markers.forEach(function (m) { m.setMap(null); });
    this.markers = ms.slice();
    this.redraw();
  };
  GridClusterer.prototype.clearBubbles = function () {
    this.bubbles.forEach(function (b) { b.setMap(null); });
    this.bubbles = [];
  };
  GridClusterer.prototype.bubbleIcon = function (n) {
    var size = n < 10 ? 30 : n < 100 ? 36 : 44;
    var bg = n < 10 ? "rgba(37,99,235,.85)" : n < 100 ? "rgba(234,88,12,.85)" : "rgba(220,38,38,.85)";
    return {
      content: "<div style='width:" + size + "px;height:" + size + "px;line-height:" + size + "px;border-radius:50%;background:" + bg +
        ";color:#fff;text-align:center;font:bold 12px sans-serif;border:2px solid #fff;box-shadow:0 1px 3px rgba(0,0,0,.4);cursor:pointer'>" + n + "</div>",
      anchor: new naver.maps.Point(size / 2, size / 2)
    };
  };
  GridClusterer.prototype.redraw = function () {
    var map = this.map, self = this;
    this.clearBubbles();
    if (map.getZoom() > this.maxZoom) {
      this.markers.forEach(function (m) { if (m.getMap() !== map) m.setMap(map); });
      return;
    }
    var proj = map.getProjection(), g = this.gridSize, cells = {}, order = [];
    var bounds = map.getBounds();
    this.markers.forEach(function (m) {
      var pos = m.getPosition();
      if (bounds && bounds.hasLatLng && !bounds.hasLatLng(pos)) { m.setMap(null); return; }
      var pt = proj.fromCoordToOffset(pos), key = Math.floor(pt.x / g) + "_" + Math.floor(pt.y / g);
      if (!cells[key]) { cells[key] = []; order.push(key); }
      cells[key].push(m);
    });
    order.forEach(function (key) {
      var ms = cells[key];
      if (ms.length === 1) { if (ms[0].getMap() !== map) ms[0].setMap(map); return; }
      var lat = 0, lng = 0;
      ms.forEach(function (m) { m.setMap(null); var p = m.getPosition(); lat += p.lat(); lng += p.lng(); });
      var b = new naver.maps.Marker({ position: new naver.maps.LatLng(lat / ms.length, lng / ms.length), map: map,
                                      icon: self.bubbleIcon(ms.length), zIndex: 50 });
      naver.maps.Event.addListener(b, "click", function () {
        var bb = new naver.maps.LatLngBounds(ms[0].getPosition(), ms[0].getPosition());
        ms.forEach(function (m) { bb.extend(m.getPosition()); });
        map.fitBounds(bb, { top: 40, right: 40, bottom: 40, left: 40 });
      });
      self.bubbles.push(b);
    });
  };
  window.GridClusterer = GridClusterer;
})();
