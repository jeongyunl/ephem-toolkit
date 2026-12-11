#!/usr/bin/env python3
"""Convert OEM state vectors to mean Keplerian elements or OMM.

Supports two modes:

mean-kepler mode:
  Fits mean Keplerian elements to the first 2 hours of OEM states using
  J2 secular propagation. The result fits the initial state exactly and
  minimizes position residuals over the fit arc.

tle mode:
  Fits TLE mean elements (SGP4-compatible) to the OEM states. Creates an
  OMM with MEAN_ELEMENT_THEORY=SGP4 and includes TLE-related parameters
  (BSTAR, MEAN_MOTION_DOT, etc.). The output OMM can be converted to a
  standard TLE format per CCSDS 502.0-B-3 (2023-04).

Usage:
    oem-to-omm --mode mean-kepler <input.oem>
    oem-to-omm --mode tle <input.oem>
    oem-to-omm --mode tle - -o -
    cat input.oem | oem-to-omm --mode tle - -o -
"""

from __future__ import annotations

import sys
import warnings
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import NoReturn, TextIO

from .oem_to_omm_cli import OemToOmmArgs
from .oem_to_omm_cli import build_arg_parser, parse_arguments

# ===================================================================
# Reporting
# ===================================================================


def report_results(
    output_text: str,
    dest: TextIO | str | Path,
    verbose: bool = False,
) -> None:
    """Write formatted output to stdout, a file, or a text stream.

    The ``verbose`` parameter is retained for call compatibility and does not
    alter output behavior.

    Parameters
    ----------
    output_text : str
        Formatted output text to write.
    dest : TextIO | str | Path
        Output destination. Use "-" for stdout, a file path, or a TextIO stream.
    verbose : bool
        If True, print status messages to stderr.
    """

    if dest == "-":
        print(output_text)
    elif isinstance(dest, (str, Path)):
        output_path = Path(dest)
        output_path.write_text(output_text + "\n", encoding="utf-8")
    else:
        # Handle TextIO stream
        dest.write(output_text)


def report_error(message: str, exit_code: int = 1) -> NoReturn:
    """Report an error message to stderr and exit.

    Parameters
    ----------
    message : str
        Error message to display.
    exit_code : int
        Exit code (default: 1).
    """
    print(message, file=sys.stderr)
    sys.exit(exit_code)


# ===================================================================
# Main
# ===================================================================


def main(argv: Sequence[str] | None = None) -> None:
    """Parse CLI arguments and dispatch to the selected conversion mode.

    Parameters
    ----------
    argv : Sequence[str] or None, optional
        Argument tokens to parse. Defaults to the process command line.

    Returns
    -------
    None
        Results are written to the selected output destination.
    """
    cli_parser = build_arg_parser()
    cli_args: OemToOmmArgs = parse_arguments(cli_parser, argv)
    from ephem_toolkit.core.cli import backend_context

    with backend_context(cli_args.backend):
        _run(cli_args)


def _run(cli_args: OemToOmmArgs) -> None:
    # Suppress warnings that tudatpy / urllib3 may emit on import.
    warnings.filterwarnings("ignore", category=SyntaxWarning)
    warnings.filterwarnings("ignore", module=r"urllib3(\..*)?")

    import numpy as np

    import ephem_toolkit.core.convert_tle as convert_tle
    import ephem_toolkit.core.provenance as provenance
    import ephem_toolkit.core.propagator.brouwer_j2 as brouwer
    import ephem_toolkit.core.ccsds.oem as oem
    import ephem_toolkit.core.ccsds.omm as omm
    import ephem_toolkit.core.time_utils as time_utils
    import ephem_toolkit.core.tle as tle

    from . import fit_brouwer
    from . import fit_common
    from . import fit_tle_main as fit_tle

    # Determine input source: file path or stdin (piped input)
    read_from_stdin: bool = cli_args.input_oem == "-"

    # Read and parse CCSDS OEM ephemeris data
    if read_from_stdin:
        oem_data = oem.CcsdsOem.read(sys.stdin)
    else:
        oem_path = Path(cli_args.input_oem)
        if not oem_path.exists():
            report_error(f"Error: Input file not found: {cli_args.input_oem}")
        oem_data = oem.CcsdsOem.from_file(oem_path)

    states: list[tuple[float, np.ndarray]] = oem_data.states
    source_comments: list[str] = list(getattr(oem_data.meta, "comments", []))
    source_header = getattr(oem_data, "header", None)
    source_classification = getattr(source_header, "classification", "")
    source_message_id = getattr(source_header, "message_id", "")

    if len(states) < 2:
        report_error("Error: At least 2 state vectors required for fitting.")

    source_ref_frame = (oem_data.meta.ref_frame or "").strip().upper()
    if source_ref_frame not in {"J2000", "EME2000", "ICRF", "GCRF"}:
        report_error(
            f"Error: OEM REF_FRAME={source_ref_frame!r} is not supported for "
            "mean-element fitting. Transform the OEM to a J2000-equivalent "
            "frame (J2000, EME2000, ICRF, or GCRF) first."
        )

    fit_span_s: float = cli_args.fit_span.total_seconds()

    try:
        source_model, source_report = provenance.resolve_source_model(
            cli_args.source_model, cli_args.source_report
        )
    except ValueError as error:
        report_error(f"Error: {error}")
    if cli_args.no_fit_report and cli_args.fit_report:
        report_error("Error: --fit-report and --no-fit-report cannot be used together")
    fit_report = (
        None
        if cli_args.no_fit_report
        else (
            cli_args.fit_report
            or provenance.default_fit_report_path(
                cli_args.input_oem, cli_args.output_omm
            )
        )
    )

    def write_report(
        target_model: str,
        diagnostics: fit_common.FitDiagnostics,
        comparisons: list[fit_common.PropagationComparison] | None = None,
    ) -> None:
        if fit_report:
            provenance.write_fit_report(
                fit_report,
                provenance={
                    "source": f"OEM/{source_model}",
                    "transformation": "fit",
                    "target_model": target_model,
                },
                diagnostics=diagnostics,
                configuration={
                    "fit_span_s": fit_span_s,
                    "mu_m3_s2": cli_args.mu_m3_s2,
                    "fit_model": cli_args.fit_model,
                    "tle_refinement": cli_args.tle_refinement,
                    "source_frame": oem_data.meta.ref_frame or "unknown",
                    "source_time_system": getattr(oem_data.meta, "time_system", None)
                    or "unknown",
                    "source_comments": list(getattr(oem_data.meta, "comments", [])),
                    "source_report": source_report,
                },
                source_report=source_report,
                residuals=provenance.comparison_residuals(comparisons or []),
            )

    def fit_summary(diagnostics: fit_common.FitDiagnostics) -> str:
        return provenance.fit_comment(
            span_s=provenance.diagnostic_value(diagnostics, "span_s", fit_span_s),
            samples=provenance.diagnostic_value(diagnostics, "n_records", len(states)),
            position_rms_m=provenance.diagnostic_value(
                diagnostics, "rms_position_m", 0.0
            ),
        )

    # Determine object name: use --object-name if provided, otherwise use OEM metadata
    object_name: str = (
        cli_args.object_name
        if cli_args.object_name
        else (oem_data.meta.object_name or "OBJECT")
    )

    # Determine object_id: use --object-id if provided, otherwise use OEM metadata
    if cli_args.object_id:
        object_id: str = cli_args.object_id
    else:
        object_id: str = oem_data.meta.object_id or "UNKNOWN"

    if cli_args.mode == "dsst":
        from ephem_toolkit.core.propagator.dsst import DsstPerturbations

        perturbations = DsstPerturbations(include_j2=True)
        try:
            fitted_mean_elements, diagnostics = fit_brouwer.fit_dsst_mean_elements(
                states,
                fit_span_s,
                cli_args.mu_m3_s2,
                perturbations=perturbations,
            )
        except Exception as error:
            report_error(f"Error fitting DSST mean elements: {error}")

        first_epoch = time_utils.tt_s_to_datetime(states[0][0])
        mean_element_theory = cli_args.theory or "DSST"

        if cli_args.output_omm:
            try:
                omm_obj = omm.keplerian_to_omm(
                    first_epoch,
                    fitted_mean_elements,
                    object_name=object_name,
                    object_id=object_id,
                    mu_m3_s2=cli_args.mu_m3_s2,
                    mean_element_theory=mean_element_theory,
                )
                omm_obj.originator = "oem_to_omm"
                omm_obj.classification = source_classification
                omm_obj.message_id = source_message_id
                omm_obj.comments = source_comments + [
                    provenance.provenance_comment(
                        source=f"OEM/{source_model}",
                        transformation="mean-element fit",
                        target_model=mean_element_theory,
                    ),
                    fit_summary(diagnostics),
                    "DSST mean elements (J2 secular fit)",
                    "Compliant with CCSDS 502.0-B-3 (2023-04)",
                ]
                if cli_args.verbose:
                    print(
                        f"DSST fit: RMS={diagnostics.rms_position_m/1000:.3f} km "
                        f"over {diagnostics.n_records} records, "
                        f"span={diagnostics.span_s:.0f}s",
                        file=sys.stderr,
                    )
                if cli_args.output_omm == "-":
                    omm_obj.write(sys.stdout)
                else:
                    omm_obj.to_file(cli_args.output_omm)
                    if cli_args.verbose:
                        print(
                            f"OMM file written to: {cli_args.output_omm}",
                            file=sys.stderr,
                        )
                write_report(mean_element_theory, diagnostics)
            except Exception as error:
                report_error(f"Error writing OMM file: {error}")
        return

    if cli_args.mode == "brouwer":
        # Run the Gauss-Newton velocity-only fit for mean elements
        fitted_mean_elements: np.ndarray
        diagnostics: fit_common.FitDiagnostics
        try:
            fitted_mean_elements, diagnostics = fit_brouwer.fit_brouwer(
                states,
                fit_span_s,
                cli_args.mu_m3_s2,
            )
        except Exception as error:
            report_error(f"Error fitting mean Keplerian elements: {error}")

        # Compute propagation comparison at 10-minute intervals
        comparison: list[fit_common.PropagationComparison] = (
            fit_brouwer.compute_brouwer_propagation_comparison(
                fitted_mean_elements,
                states,
                cli_args.mu_m3_s2,
                fit_span_s,
                interval_s=600.0,
            )
        )

        # Format and report output
        first_epoch: datetime = time_utils.tt_s_to_datetime(states[0][0])
        output_text: str = fit_brouwer.format_brouwer_output(
            first_epoch, fitted_mean_elements, diagnostics, comparison
        )

        # Report results to stderr in verbose mode when output is stdout
        if cli_args.verbose and cli_args.output_omm == "-":
            print(output_text, file=sys.stderr)
        elif cli_args.verbose:
            report_results(output_text, "-", cli_args.verbose)

        # Save OMM format if requested (convert mean to osculating first)
        if cli_args.output_omm:
            try:
                osculating_elements: np.ndarray = brouwer.brouwer_mean_to_osculating(
                    fitted_mean_elements
                )
                mean_element_theory = cli_args.theory or "BROUWER-LYDDANE"
                omm_obj: omm.CcsdsOmm = omm.keplerian_to_omm(
                    first_epoch,
                    osculating_elements,
                    object_name=object_name,
                    object_id=object_id,
                    mu_m3_s2=cli_args.mu_m3_s2,
                    mean_element_theory=mean_element_theory,
                )
                omm_obj.originator = "oem_to_omm"
                omm_obj.classification = source_classification
                omm_obj.message_id = source_message_id
                omm_obj.comments = source_comments + [
                    provenance.provenance_comment(
                        source=f"OEM/{source_model}",
                        transformation="mean-element fit",
                        target_model=mean_element_theory,
                    ),
                    fit_summary(diagnostics),
                ]
                if cli_args.output_omm == "-":
                    omm_obj.write(sys.stdout)
                else:
                    omm_obj.to_file(cli_args.output_omm)
                    if cli_args.verbose:
                        print(
                            f"OMM file written to: {cli_args.output_omm}",
                            file=sys.stderr,
                        )
                    write_report(mean_element_theory, diagnostics, comparison)
            except Exception as error:
                report_error(f"Error writing OMM file: {error}")
        return

    if cli_args.mode == "tle":
        if not (0 <= cli_args.tle_norad_cat_id <= 99999):
            report_error("Error: --norad-cat-id must be in [0, 99999]")
        if not (0 <= cli_args.tle_ephemeris_type <= 9):
            report_error("Error: --ephemeris-type must be in [0, 9]")
        if not (0 <= cli_args.tle_element_set_no <= 9999):
            report_error("Error: --element-set-no must be in [0, 9999]")
        if not (0 <= cli_args.tle_rev_at_epoch <= 99999):
            report_error("Error: --rev-at-epoch must be in [0, 99999]")

        tle_obj: tle.Tle
        diagnostics: fit_common.FitDiagnostics
        try:
            tle_obj, diagnostics = fit_tle.fit_tle(
                states,
                fit_span_s,
                cli_args.tle_refinement,
                cli_args.mu_m3_s2,
                object_name=object_name,
                object_id=object_id,
                norad_cat_id=cli_args.tle_norad_cat_id,
                classification_type=cli_args.tle_classification_type,
                ephemeris_type=cli_args.tle_ephemeris_type,
                element_set_number=cli_args.tle_element_set_no,
                revolution_number_at_epoch=cli_args.tle_rev_at_epoch,
            )
        except Exception as error:
            import traceback

            traceback.print_exc()
            report_error(f"Error fitting TLE elements: {error}")

        comparison: list[fit_common.PropagationComparison] = (
            fit_tle.compute_tle_propagation_comparison(
                tle_obj, states, cli_args.mu_m3_s2, fit_span_s, interval_s=600.0
            )
        )

        first_epoch: datetime = time_utils.tt_s_to_datetime(states[0][0])
        output_text: str = fit_tle.format_tle_output(
            first_epoch, tle_obj, diagnostics, comparison
        )

        if cli_args.verbose and cli_args.output_omm == "-":
            print(output_text, file=sys.stderr)
        elif cli_args.verbose:
            report_results(output_text, "-", cli_args.verbose)

        if cli_args.output_omm:
            try:
                omm_obj: omm.CcsdsOmm = convert_tle.tle_to_omm(
                    tle_obj,
                    creation_date=time_utils.datetime_to_iso8601(
                        datetime.now(timezone.utc), fractional_second_places=3
                    ),
                    originator="oem_to_omm",
                )
                omm_obj.originator = "oem_to_omm"
                omm_obj.classification = source_classification
                omm_obj.message_id = source_message_id
                omm_obj.comments = source_comments + [
                    provenance.provenance_comment(
                        source=f"OEM/{source_model}",
                        transformation="SGP4-compatible mean-element fit",
                        target_model="SGP4",
                    ),
                    fit_summary(diagnostics),
                    "TLE mean elements (SGP4-compatible)",
                    "Compliant with CCSDS 502.0-B-3 (2023-04)",
                ]
                if cli_args.output_omm == "-":
                    omm_obj.write(sys.stdout)
                else:
                    omm_obj.to_file(cli_args.output_omm)
                    if cli_args.verbose:
                        print(
                            f"OMM file written to: {cli_args.output_omm}",
                            file=sys.stderr,
                        )
                write_report("SGP4", diagnostics, comparison)
            except Exception as error:
                report_error(f"Error writing OMM file: {error}")
        return


def cli(argv: Sequence[str] | None = None) -> int:
    """Run the OEM-to-OMM command-line interface."""
    from ephem_toolkit.core.cli import run_cli

    return run_cli(main, argv)


if __name__ == "__main__":
    raise SystemExit(cli())
