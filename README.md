# Nuclide Chart Generator

The beta version of the program was developed by ZHANG Cheng (intern), a junior majoring in Applied Physics at South China University of Technology, July, 2026. 
This version use basic Python 3 library to generate SVG image of the Nuclide Chart based on NUBASE tables.

The updated version add PDF/PNG of the Nuclide Chart via Inkscape or Playwright.

## Requirement

- `Python 3`
- [Inkscape](https://inkscape.org/) or [chromium](https://playwright.dev/python/docs/chrome-extensions)(Only for generating PDF/PNG)

## Usages

- `./`: direct CLI
```powershell
# 1. Generate a chart of nuclides 2026 including isomers
python plot_chart.py 2026 with-isomer

# 2. Generate a chart of nuclides 2026 without isomers
python plot_chart.py 2026 without-isomer

# 3. Support for shorthand notation (e.g., 97 / 20 / 26 and with / without)
python plot_chart.py 97 with
python plot_chart.py 20 without

# 4. Pass additional parameters to the underlying script (e.g., do not generate CSV/JSON, adjust coordinate ranges, etc.)
python plot_chart.py 2026 with-isomer --no-csv --no-stats --max-n 180
```

- `nubase-files`: storage nubase tables from [amdc](https://amdc.impcas.ac.cn/web/nubase_en.html). used for drawing the Nuclide Chart.
- `without-isomer`: generate a Nuclide Chart with only the G.S. nuclides.

```powershell
> cd without-isomer
> python draw_nuclide_chart.py "../nubase-files/nubase_4.mas20.txt" ` 
		--output nubase2020_chart.svg `
		--csv clean_display_data.csv `
		--stats chart_stats.json
```

- `with-isomer`: generate a Nuclide Chart containing no more than one isomeric state, if such a state exists for the nuclide.

```powershell
> cd with-isomer
> python draw_nuclide_chart.py "../nubase-files/nubase_4.mas20.txt" ` 
		--output nubase2020_chart.svg `
		--csv clean_display_data.csv `
		--stats chart_stats.json
```

## Cite
Y.F. Luo, X.L. Yan, et al. NUCL PHYS REV, 2023, 40(1):121-139. DOI:[10.11804/NuclPhysRev.40.2023018](10.11804/NuclPhysRev.40.2023018).
