  // Values shared by every style (PB-160): the spacing scale and the CSS stack of each font family.
  // scripts/gen-theme.py reads this file (the lock covers it): PN.Space in PNTheme+Tokens.swift, --space-1..6 in the
  // GENERATED block of app/Resources/tips/tokens.css, the font stacks of web/theme.css. Keep one entry per line.
  const SPACE = [4, 8, 12, 16, 20, 24];
  const FONT_STACK = {
    'Barlow Condensed': "'Barlow Condensed', 'Arial Narrow', sans-serif",
    'Barlow': "'Barlow', -apple-system, system-ui, 'Helvetica Neue', Arial, sans-serif",
    'Inter Tight': "'Inter Tight', -apple-system, system-ui, 'Helvetica Neue', Arial, sans-serif",
    'JetBrains Mono': "'JetBrains Mono', ui-monospace, Menlo, monospace",
    'IBM Plex Mono': "'IBM Plex Mono', ui-monospace, Menlo, monospace",
    'system-ui': "-apple-system, system-ui, 'Helvetica Neue', Arial, sans-serif",
    'ui-monospace': "ui-monospace, 'SF Mono', Menlo, monospace",
  };
