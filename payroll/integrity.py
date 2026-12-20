"""Every salary row must add up (20-12-2026, after NGTS27's November row showed the wrong pay).

The engine adds the figures up when it works a row out. These checks read the row back as it is saved, so a mistake
around the engine (a page that drops an input, a method that quietly pays a cut back as incentive) stops the save
instead of reaching the salary sheet, and a row saved by older code is pointed out on the month page, the register
and the daily report.
"""
from django.utils.translation import gettext as _

from core.formatting import indian_format, plain_number


def line_problems(line):
    """What does not add up in one salary row, in plain words. Empty list = the row is right."""
    problems = []

    def rs(value):
        return f"₹{indian_format(value)}"

    earnings = (line.earned_basic + line.earned_da + line.earned_hra + line.earned_conveyance + line.earned_other
                + line.ot_pay + line.incentive_pay)
    if line.gross != earnings:
        problems.append(_("gross %(gross)s is not the earnings added up (%(sum)s)")
                        % {"gross": rs(line.gross), "sum": rs(earnings)})
    deductions = line.ee_pf + line.ee_esi + line.pt + line.tds + line.advance + line.other_deduction_amt
    if line.total_deductions != deductions:
        problems.append(_("total deductions %(total)s are not the deductions added up (%(sum)s)")
                        % {"total": rs(line.total_deductions), "sum": rs(deductions)})
    if line.net_pay != line.gross - line.total_deductions:
        problems.append(_("net pay %(net)s is not gross less deductions (%(right)s)")
                        % {"net": rs(line.net_pay), "right": rs(line.gross - line.total_deductions)})
    if line.net_pay < 0:
        problems.append(_("net pay is below zero"))
    cost = line.gross + line.er_eps + line.er_epf + line.edli + line.pf_admin + line.er_esi
    if line.employer_cost != cost:
        problems.append(_("employer cost %(cost)s is not gross plus the employer's PF and ESI (%(sum)s)")
                        % {"cost": rs(line.employer_cost), "sum": rs(cost)})
    if line.paid_days + line.lop != line.days_in_month:
        problems.append(_("paid days %(paid)s and unpaid days %(lop)s do not make the %(days)s days of the month")
                        % {"paid": plain_number(line.paid_days), "lop": plain_number(line.lop),
                           "days": line.days_in_month})
    if line.advance != line.advance_deduction:
        problems.append(_("the advance cut %(cut)s is not the advance written for the month (%(written)s)")
                        % {"cut": rs(line.advance), "written": rs(line.advance_deduction)})
    if line.other_deduction_amt != line.other_deduction:
        problems.append(_("the other deduction %(cut)s is not the one written for the month (%(written)s)")
                        % {"cut": rs(line.other_deduction_amt), "written": rs(line.other_deduction)})
    if line.take_home is not None and "TAKE_HOME_NOT_EXACT" not in (line.warnings or []):
        due = line.take_home - line.advance - line.other_deduction_amt
        if line.net_pay != due:
            problems.append(_("net pay %(net)s should be the take-home %(take_home)s less the advance and other "
                              "deduction (%(due)s)")
                            % {"net": rs(line.net_pay), "take_home": rs(line.take_home), "due": rs(due)})
    return problems


def row_problems(lines):
    """[(line, [problems])] for the rows of a month that do not add up."""
    found = []
    for line in lines:
        problems = line_problems(line)
        if problems:
            found.append((line, problems))
    return found
