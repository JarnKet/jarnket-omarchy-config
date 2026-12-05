<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 512 512">
  <title>Strata</title>
  <desc>Strata's mark as three stacked layers stepping down to the left, like rock strata, each with a hard shadow, in the theme's colors, on a transparent background.</desc>
  <defs>
    <linearGradient id="main" x1="0" y1="0" x2="1" y2="1">
      <stop stop-color="{{ icon_main }}"/>
      <stop offset="1" stop-color="{{ icon_main_end }}"/>
    </linearGradient>
    <path id="layer" d="M60 0H232Q252 0 244 18L224 62Q216 80 196 80H24Q4 80 12 62L32 18Q40 0 60 0Z"/>
  </defs>
  <g transform="translate(256 256) scale(1.2) translate(-256 -256)">
    <!-- Top layer, furthest right. -->
    <g transform="translate(176 112)">
      <use href="#layer" fill="{{ icon_shadow }}" transform="translate(0 8)"/>
      <use href="#layer" fill="url(#main)"/>
    </g>
    <!-- Middle layer, in the mark color. -->
    <g transform="translate(132 216)">
      <use href="#layer" fill="{{ icon_shadow }}" transform="translate(0 8)"/>
      <use href="#layer" fill="{{ icon_mark }}"/>
    </g>
    <!-- Bottom layer, furthest left. -->
    <g transform="translate(88 320)">
      <use href="#layer" fill="{{ icon_shadow }}" transform="translate(0 8)"/>
      <use href="#layer" fill="url(#main)"/>
    </g>
  </g>
</svg>
