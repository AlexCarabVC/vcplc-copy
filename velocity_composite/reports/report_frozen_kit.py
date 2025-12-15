from odoo import api, models, fields
from datetime import timedelta
from odoo.fields import Datetime

class FrozenKitMaterialHistory(models.AbstractModel):
    _name = "report.velocity_composite.report_frozen_kit_page"
    _description = "Frozen Kit Material History Sheet Report"

    @api.model
    def _get_report_values(self, docids, data=None):
        StockLot = self.env["stock.lot"]
        LotTracker = self.env["velocity_composite.lot_tracker"]
        MoveLine = self.env["stock.move.line"]

        lots = StockLot.browse(docids)

        # used only for printing
        now_dt = fields.Datetime.now()
        extra = {}

        # components per lot
        components_by_lot = {
            lot.id: LotTracker.search([
                ("lot_id", "=", lot.id),
            ])
            for lot in lots
        }

        expiry_by_tracker = {}
        new_ambient_expiry_by_tracker = {}
        kit_delta_by_lot = {}

        for lot in lots:
            trackers = components_by_lot[lot.id]

            # kit-level delta (HOURS)
            kit_remaining = lot.vc_remaining_life_hrs or 0.0
            kit_current = lot.vc_current_remaining_life_hrs or 0.0
            kit_delta_hrs = kit_remaining - kit_current
            kit_delta_by_lot[lot.id] = kit_delta_hrs

            expiry_by_tracker[lot.id] = {}
            new_ambient_expiry_by_tracker[lot.id] = {}

            # latest move date for the lot/serial
            last_move = MoveLine.search(
                [("lot_id", "=", lot.id)],
                order="date desc",
                limit=1,
            )

            base_dt = None
            if last_move and last_move.date:
                base_dt = Datetime.from_string(last_move.date) - timedelta(
                    hours=kit_delta_hrs
                )

            for tr in trackers:
                if base_dt and tr.remaining_life:
                    expiry_dt = base_dt + timedelta(hours=tr.remaining_life)

                    expiry_by_tracker[lot.id][tr.id] = expiry_dt.date()
                    new_ambient_expiry_by_tracker[lot.id][tr.id] = expiry_dt.date()
                else:
                    expiry_by_tracker[lot.id][tr.id] = None
                    new_ambient_expiry_by_tracker[lot.id][tr.id] = None

        for lot in lots:
            product = lot.product_id
            extra[lot.id] = {
                "batch_no": lot.name,
                "print_date": now_dt,
                "kit_ref": product.default_code or "",
                "kit_rev": getattr(product, "vc_revision", ""),
                "kit_desc": product.name or "",
                "part_no": getattr(product, "vc_customer_part_no", "") or "",
                "sales_desc": product.description_sale or "",
            }

        return {
            "doc_ids": docids,
            "doc_model": "stock.lot",
            "docs": lots,
            "components_by_lot": components_by_lot,
            "extra": extra,
            "expiry_by_tracker": expiry_by_tracker,
            "new_ambient_expiry_by_tracker": new_ambient_expiry_by_tracker,
            "kit_delta_by_lot": kit_delta_by_lot,
        }

