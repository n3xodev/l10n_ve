/** @odoo-module **/

import { onWillStart, useState } from "@odoo/owl";
import { ClosePosPopup } from "@point_of_sale/app/components/popups/closing_popup/closing_popup";
import { patch } from "@web/core/utils/patch";
import { useService } from "@web/core/utils/hooks";
import { _t } from "@web/core/l10n/translation";
import { SelectionPopup } from "@point_of_sale/app/components/popups/selection_popup/selection_popup";
import { makeAwaitable } from "@point_of_sale/app/utils/make_awaitable_dialog";
import { l10nVeFiscalSerialExecuteReport } from "@l10n_ve_fiscal_serial/fiscal_serial/fiscal_serial_report";
import { TfhkaWebSerialTransport } from "@l10n_ve_fiscal_serial/fiscal_serial/tfhka_transport_webserial";
import {
    l10nVeFiscalSerialPosConfigIsFiscalMachine,
    l10nVeFiscalSerialPosGetConfigFiscalMachine,
    l10nVeFiscalSerialPosGetConfigFiscalMachineId,
    l10nVeFiscalSerialPosGetFiscalMachine,
    l10nVeFiscalSerialPosGetFiscalMachineId,
    l10nVeFiscalSerialPosIsFiscalMachine,
} from "../../fiscal_serial_pos_print";

function l10nVeFiscalMachineLabel(machine) {
    const name = (machine?.name || "").trim();
    const serial = (machine?.registered_serial || "").trim();
    if (name && serial && !name.toUpperCase().includes(serial.toUpperCase())) {
        return `${name} (${serial})`;
    }
    return name || serial || _t("Máquina fiscal");
}

function l10nVeNormalizePosMachine(machine) {
    if (!machine) {
        return null;
    }
    const id = Number(machine.id || machine.machine_id || 0) || 0;
    if (!id) {
        return null;
    }
    return {
        id,
        name: machine.name || "",
        registered_serial: machine.registered_serial || "",
        serial_port: machine.serial_port || "",
        baudrate: machine.baudrate || "9600",
        parity: machine.parity || "even",
        webserial_usb_vendor_id: machine.webserial_usb_vendor_id || 0,
        webserial_usb_product_id: machine.webserial_usb_product_id || 0,
        webserial_usb_serial_number: machine.webserial_usb_serial_number || "",
        use_emulator: Boolean(machine.use_emulator),
    };
}

function l10nVePosLocalMachines(pos) {
    const model = pos?.models?.["l10n.ve.fiscal.machine"];
    const records =
        (typeof model?.getAll === "function" && model.getAll()) ||
        (typeof model?.readAll === "function" && model.readAll()) ||
        [];
    return records.map(l10nVeNormalizePosMachine).filter(Boolean);
}

patch(ClosePosPopup.prototype, {
    setup() {
        super.setup(...arguments);
        this.notification = useService("notification");
        this.l10nVeFiscalConnection = useService("l10n_ve_fiscal_connection");
        this.l10nVeFiscalClose = useState({
            machineId: false,
            machines: [],
        });
        onWillStart(async () => {
            if (!this.l10nVeShowFiscalReports) {
                return;
            }
            await this.l10nVeEnsureFiscalMachines();
        });
    },

    get l10nVeShowFiscalReports() {
        return l10nVeFiscalSerialPosConfigIsFiscalMachine(this.pos);
    },

    get l10nVeSelectedFiscalMachine() {
        const machineId = Number(this.l10nVeFiscalClose.machineId) || 0;
        if (!machineId) {
            return null;
        }
        return (
            this.l10nVeFiscalClose.machines.find(
                (item) => Number(item.id) === machineId
            ) || null
        );
    },

    l10nVeFiscalMachineLabel(machine) {
        return l10nVeFiscalMachineLabel(machine);
    },

    async l10nVeEnsureFiscalMachines() {
        const connection = this.l10nVeFiscalConnection;
        if (!connection) {
            return;
        }
        if (connection.loadSystrayData) {
            try {
                await connection.loadSystrayData();
            } catch (error) {
                console.warn(
                    "[l10n_ve_fiscal_serial_pos] Cierre: systray fiscal offline",
                    error
                );
            }
        }
        const isOrderFiscal = l10nVeFiscalSerialPosIsFiscalMachine(this.pos);
        const preferredMachine = l10nVeNormalizePosMachine(
            l10nVeFiscalSerialPosGetConfigFiscalMachine(this.pos) ||
                (isOrderFiscal && l10nVeFiscalSerialPosGetFiscalMachine(this.pos)) ||
                null
        );
        const preferredMachineId =
            Number(l10nVeFiscalSerialPosGetConfigFiscalMachineId(this.pos)) ||
            (isOrderFiscal &&
                Number(l10nVeFiscalSerialPosGetFiscalMachineId(this.pos))) ||
            Number(preferredMachine?.id) ||
            0;
        if (connection.refreshAuthorization) {
            try {
                await connection.refreshAuthorization({ preferredMachineId });
            } catch (error) {
                console.warn(
                    "[l10n_ve_fiscal_serial_pos] Cierre: autorización fiscal local falló",
                    error
                );
            }
        }
        const allMachines = connection.state.machines?.length
            ? connection.state.machines
            : l10nVePosLocalMachines(this.pos);
        const openMachine =
            connection.state.portOpen && connection.state.machine
                ? connection.state.machine
                : null;
        const machines = TfhkaWebSerialTransport.resolveSelectableMachines({
            authorizedMachines: connection.state.authorizedMachines || [],
            allMachines,
            preferredMachine:
                preferredMachine ||
                (preferredMachineId ? { id: preferredMachineId } : null),
            openMachine,
        });
        this.l10nVeFiscalClose.machines = machines;
        const preferredId =
            preferredMachineId ||
            Number(connection.state.machine?.id) ||
            Number(machines[0]?.id) ||
            0;
        const exists = machines.some((item) => Number(item.id) === preferredId);
        this.l10nVeFiscalClose.machineId = exists
            ? preferredId
            : Number(machines[0]?.id) || false;
    },

    l10nVeOnFiscalMachineChange(ev) {
        this.l10nVeFiscalClose.machineId = Number(ev.target.value) || false;
    },

    async l10nVeSelectFiscalMachine() {
        await this.l10nVeEnsureFiscalMachines();
        const machines = this.l10nVeFiscalClose.machines;
        if (!machines.length) {
            this.notification.add(
                _t(
                    "No hay máquinas fiscales autorizadas en este navegador. Use «Conectar» en el systray fiscal para autorizar el puerto USB."
                ),
                { type: "warning" }
            );
            return null;
        }
        if (machines.length === 1) {
            this.l10nVeFiscalClose.machineId = machines[0].id;
            return machines[0];
        }
        const selected = await makeAwaitable(this.dialog, SelectionPopup, {
            title: _t("Máquina fiscal"),
            list: machines.map((machine) => ({
                id: machine.id,
                label: l10nVeFiscalMachineLabel(machine),
                isSelected: machine.id === this.l10nVeFiscalClose.machineId,
                item: machine,
            })),
        });
        if (!selected) {
            return null;
        }
        this.l10nVeFiscalClose.machineId = selected.id;
        return selected;
    },

    async l10nVeResolveReportMachine() {
        const machine = this.l10nVeSelectedFiscalMachine;
        if (machine) {
            return machine;
        }
        return this.l10nVeSelectFiscalMachine();
    },

    async l10nVePrintFiscalReport(action) {
        const machine = await this.l10nVeResolveReportMachine();
        if (!machine) {
            return false;
        }
        return l10nVeFiscalSerialExecuteReport({
            env: this.env,
            action,
            machine,
            logTag: "[l10n_ve_fiscal_serial_pos]",
        });
    },

    async l10nVePrintXReport() {
        return this.l10nVePrintFiscalReport("report_x");
    },

    async l10nVePrintZReport() {
        return this.l10nVePrintFiscalReport("report_z");
    },
});
