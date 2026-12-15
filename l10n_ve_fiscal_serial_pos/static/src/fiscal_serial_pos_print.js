/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import { ConnectionAbortedError, ConnectionLostError, RPCError } from "@web/core/network/rpc";
import { createFiscalSerialAuditLogger } from "@l10n_ve_fiscal_serial/fiscal_serial/fiscal_serial_audit";
import { TfhkaWebSerialTransport } from "@l10n_ve_fiscal_serial/fiscal_serial/tfhka_transport_webserial";

function l10nVeFiscalSerialPosExtractId(recordOrId) {
    if (!recordOrId) {
        return false;
    }
    if (Array.isArray(recordOrId)) {
        return Number(recordOrId[0]) || false;
    }
    if (typeof recordOrId === "object") {
        return Number(recordOrId.id) || false;
    }
    return Number(recordOrId) || false;
}

function l10nVeFiscalSerialPosResolveRecord(pos, modelName, recordOrId) {
    if (!recordOrId) {
        return false;
    }
    const model = pos?.models?.[modelName];
    if (Array.isArray(recordOrId)) {
        const id = Number(recordOrId[0]) || 0;
        return id ? model?.get?.(id) || false : false;
    }
    if (typeof recordOrId === "object") {
        return recordOrId;
    }
    const id = Number(recordOrId) || 0;
    return id ? model?.get?.(id) || false : false;
}

function l10nVeFiscalSerialPosResolveOrder(pos, order = null) {
    return order || (typeof pos?.getOrder === "function" ? pos.getOrder() : null);
}

function l10nVeFiscalSerialPosIsConnectivityError(error, pos) {
    if (error instanceof RPCError || error?.name === "RPC_ERROR") {
        return false;
    }
    return (
        error instanceof ConnectionLostError ||
        error instanceof ConnectionAbortedError ||
        l10nVeFiscalSerialPosIsOffline(pos)
    );
}

export function l10nVeFiscalSerialPosGetInvoiceJournal(pos, order = null) {
    const targetOrder = l10nVeFiscalSerialPosResolveOrder(pos, order);
    const orderJournalRef =
        targetOrder?.invoice_journal_id ?? targetOrder?.raw?.invoice_journal_id;
    if (orderJournalRef) {
        return l10nVeFiscalSerialPosResolveRecord(
            pos,
            "account.journal",
            orderJournalRef
        );
    }
    return l10nVeFiscalSerialPosResolveRecord(
        pos,
        "account.journal",
        pos?.config?.invoice_journal_id
    );
}

export function l10nVeFiscalSerialPosGetEmissionMedium(pos, order = null) {
    const targetOrder = l10nVeFiscalSerialPosResolveOrder(pos, order);
    const isScopeMode =
        typeof targetOrder?.isL10nVeScopePosMode === "function"
            ? targetOrder.isL10nVeScopePosMode()
            : true;
    if (isScopeMode) {
        const documentMode =
            targetOrder?.getL10nVeEffectiveDocumentMode?.() ||
            targetOrder?.l10n_ve_document_mode ||
            targetOrder?.raw?.l10n_ve_document_mode;
        if (documentMode === "receipt") {
            return "";
        }
    }
    const journal = l10nVeFiscalSerialPosGetInvoiceJournal(pos, targetOrder);
    if (journal) {
        const scope = journal.journal_scope || journal.raw?.journal_scope;
        if (scope === "operativo") {
            return "";
        }
        return (
            journal.l10n_ve_emission_medium ||
            journal.raw?.l10n_ve_emission_medium ||
            ""
        );
    }
    const orderJournalRef =
        targetOrder?.invoice_journal_id ?? targetOrder?.raw?.invoice_journal_id;
    if (orderJournalRef) {
        return "";
    }
    return pos?.config?.l10n_ve_invoice_journal_emission_medium || "";
}

export function l10nVeFiscalSerialPosGetConfigFiscalJournal(pos) {
    const config = pos?.config;
    if (!config) {
        return false;
    }
    const fiscalRef =
        config.l10n_ve_fiscal_invoice_journal_id ??
        config.raw?.l10n_ve_fiscal_invoice_journal_id;
    const journalRef = fiscalRef || config.invoice_journal_id;
    return l10nVeFiscalSerialPosResolveRecord(pos, "account.journal", journalRef);
}

export function l10nVeFiscalSerialPosGetConfigEmissionMedium(pos) {
    const journal = l10nVeFiscalSerialPosGetConfigFiscalJournal(pos);
    if (journal) {
        const scope = journal.journal_scope || journal.raw?.journal_scope;
        if (scope === "operativo") {
            return "";
        }
        return (
            journal.l10n_ve_emission_medium ||
            journal.raw?.l10n_ve_emission_medium ||
            ""
        );
    }
    const fiscalRef =
        pos?.config?.l10n_ve_fiscal_invoice_journal_id ??
        pos?.config?.raw?.l10n_ve_fiscal_invoice_journal_id;
    if (fiscalRef) {
        return "";
    }
    return pos?.config?.l10n_ve_invoice_journal_emission_medium || "";
}

export function l10nVeFiscalSerialPosConfigIsFiscalMachine(pos) {
    const country =
        pos?.company?.country_id?.code || pos?.company?.account_fiscal_country_id?.code;
    return (
        country === "VE" &&
        l10nVeFiscalSerialPosGetConfigEmissionMedium(pos) === "fiscal_machine"
    );
}

export function l10nVeFiscalSerialPosGetConfigFiscalMachineId(pos) {
    const journal = l10nVeFiscalSerialPosGetConfigFiscalJournal(pos);
    return l10nVeFiscalSerialPosExtractId(journal?.l10n_ve_fiscal_machine_id);
}

export function l10nVeFiscalSerialPosGetConfigFiscalMachine(pos) {
    const journal = l10nVeFiscalSerialPosGetConfigFiscalJournal(pos);
    if (!journal) {
        return false;
    }
    return l10nVeFiscalSerialPosResolveRecord(
        pos,
        "l10n.ve.fiscal.machine",
        journal.l10n_ve_fiscal_machine_id
    );
}

export function l10nVeFiscalSerialPosGetFiscalMachineId(pos, order = null) {
    const journal = l10nVeFiscalSerialPosGetInvoiceJournal(pos, order);
    if (!journal) {
        return false;
    }
    return l10nVeFiscalSerialPosExtractId(journal.l10n_ve_fiscal_machine_id);
}

export function l10nVeFiscalSerialPosIsFiscalMachine(pos, order = null) {
    const country =
        pos?.company?.country_id?.code || pos?.company?.account_fiscal_country_id?.code;
    return (
        country === "VE" &&
        l10nVeFiscalSerialPosGetEmissionMedium(pos, order) === "fiscal_machine"
    );
}

export function l10nVeFiscalSerialPosGetFiscalMachine(pos, order = null) {
    const journal = l10nVeFiscalSerialPosGetInvoiceJournal(pos, order);
    if (!journal) {
        return false;
    }
    return l10nVeFiscalSerialPosResolveRecord(
        pos,
        "l10n.ve.fiscal.machine",
        journal.l10n_ve_fiscal_machine_id
    );
}

export function l10nVeFiscalSerialPosIncrementCounter(value, minWidth = 8) {
    const digits = String(value || "").replace(/\D/g, "");
    if (!digits) {
        return false;
    }
    const width = Math.max(digits.length, minWidth);
    return String(Number.parseInt(digits, 10) + 1).padStart(width, "0");
}

export function l10nVeFiscalSerialPosLastNumberForPlaceholders(pos, machine, order = null) {
    const targetOrder = l10nVeFiscalSerialPosResolveOrder(pos, order);
    if (Boolean(targetOrder?.isRefund)) {
        return machine.last_credit_note_number;
    }
    return machine.last_invoice_number;
}

export function l10nVeFiscalSerialPosGetNextPlaceholders(pos, order = null) {
    const machine = l10nVeFiscalSerialPosGetFiscalMachine(pos, order);
    if (!machine) {
        return {
            serial: false,
            invoice_number: false,
            report_z: false,
        };
    }
    return {
        serial: (machine.registered_serial || "").trim() || false,
        invoice_number: l10nVeFiscalSerialPosIncrementCounter(
            l10nVeFiscalSerialPosLastNumberForPlaceholders(pos, machine, order),
            8
        ),
        report_z: l10nVeFiscalSerialPosIncrementCounter(
            machine.daily_closure_counter,
            4
        ),
    };
}

export function l10nVeFiscalSerialPosIsOffline(pos) {
    return Boolean(pos?.data?.network?.offline);
}

export function l10nVeFiscalSerialPosMapTaxCode(taxAmount) {
    const amount = Math.abs(Number(taxAmount) || 0);
    if (amount <= 0) {
        return "0";
    }
    if (amount <= 8) {
        return "2";
    }
    if (amount <= 16) {
        return "1";
    }
    return "3";
}

export function l10nVeFiscalSerialPosPaymentCode(paymentMethod) {
    const code = String(paymentMethod?.l10n_ve_fiscal_payment_code || "").trim();
    if (code) {
        return code.padStart(2, "0");
    }
    return paymentMethod?.is_cash_count ? "01" : "02";
}

export function l10nVeFiscalSerialPosMachineConfig(pos, order = null) {
    const machine = l10nVeFiscalSerialPosGetFiscalMachine(pos, order);
    if (!machine) {
        return {};
    }
    const company = pos.company || {};
    const baud = machine.baudrate || "9600";
    return {
        machine_id: machine.id,
        name: machine.name || "",
        registered_serial: machine.registered_serial || "",
        baudrate: Number.parseInt(baud, 10) || 9600,
        parity: ["none", "even", "odd"].includes(machine.parity) ? machine.parity : "even",
        flag_21: company.l10n_ve_fiscal_flag_21 || "30",
        flag_50: company.l10n_ve_fiscal_flag_50 || "01",
        use_barcode: Boolean(company.l10n_ve_fiscal_use_barcode),
        footer_lines: [],
        payment_methods: [],
        use_emulator: Boolean(machine.use_emulator),
        send_default_code_in_name: Boolean(machine.send_default_code_in_name),
        serial_port: machine.serial_port || "",
        webserial_usb_vendor_id: machine.webserial_usb_vendor_id || 0,
        webserial_usb_product_id: machine.webserial_usb_product_id || 0,
        webserial_usb_serial_number: machine.webserial_usb_serial_number || "",
    };
}

export function l10nVeFiscalSerialPosNormalizeReprintNumber(number) {
    const digits = String(number || "").replace(/\D/g, "");
    if (!digits) {
        return "0000000";
    }
    return digits.slice(-7).padStart(7, "0");
}

export function l10nVeFiscalSerialPosOrderFiscalNumber(order) {
    return (
        order?.l10n_ve_pos_fiscal_invoice_number ||
        order?.raw?.l10n_ve_pos_fiscal_invoice_number ||
        false
    );
}

export function l10nVeFiscalSerialPosBuildLocalReprintPayload(pos, order) {
    if (!l10nVeFiscalSerialPosIsFiscalMachine(pos, order)) {
        throw new Error(
            _t("El diario del documento no está configurado como máquina fiscal.")
        );
    }
    const machineConfig = l10nVeFiscalSerialPosMachineConfig(pos, order);
    if (!machineConfig.machine_id) {
        throw new Error(
            _t("El diario de facturación no tiene máquina fiscal configurada.")
        );
    }
    const fiscalNumber = l10nVeFiscalSerialPosOrderFiscalNumber(order);
    if (!fiscalNumber) {
        throw new Error(_t("La orden no tiene número fiscal para reimprimir."));
    }
    const isRefund =
        Boolean(order?.isRefund);
    return {
        l10n_ve_print_action: "reprint",
        type: isRefund ? "out_refund" : "out_invoice",
        reprint_document_type: isRefund ? "out_refund" : "out_invoice",
        mf_number: l10nVeFiscalSerialPosNormalizeReprintNumber(fiscalNumber),
        move_id: order?.raw?.account_move || false,
        fiscal_machine: machineConfig,
    };
}

export function l10nVeFiscalSerialPosBuildLocalPayload(pos, order) {
    if (!l10nVeFiscalSerialPosIsFiscalMachine(pos, order)) {
        throw new Error(
            _t("El diario del documento no está configurado como máquina fiscal.")
        );
    }
    if (l10nVeFiscalSerialPosOrderFiscalNumber(order)) {
        return l10nVeFiscalSerialPosBuildLocalReprintPayload(pos, order);
    }
    const machineConfig = l10nVeFiscalSerialPosMachineConfig(pos, order);
    if (!machineConfig.machine_id) {
        throw new Error(
            _t("El diario de facturación no tiene máquina fiscal configurada.")
        );
    }
    const partner = order?.getPartner?.() || order?.partner_id || {};
    const isRefund =
        Boolean(order?.isRefund);
    let globalDiscountAmount = 0;
    if (typeof order?._l10nVeGetFiscalGlobalDiscountAmount === "function") {
        globalDiscountAmount = Math.abs(
            Number(order._l10nVeGetFiscalGlobalDiscountAmount()) || 0
        );
    }
    // NOTE: Odoo 19 removed `get_unit_price`/`get_all_prices`/`get_taxes` from
    // PosOrderline without a single drop-in replacement (pricing now goes
    // through the `prices`/`unitPrices` getters, which return a different
    // shape). The `?.()` fallbacks below already degrade gracefully to the
    // raw stored fields (`price_unit`, `discount`, `tax_ids`) and to a
    // percentage-based discount estimate, which is only used here in the
    // local/offline fiscal-printing fallback (the primary path calls the
    // server, which computes exact amounts).
    const invoiceLines = [];
    for (const line of order?.lines || []) {
        const isEwallet =
            typeof order?._l10nVeIsEwalletRewardLine === "function" &&
            order._l10nVeIsEwalletRewardLine(line);
        if (isEwallet) {
            continue;
        }
        const isGlobalDiscount =
            Boolean(line?.l10n_ve_global_discount) ||
            Boolean(line?.is_reward_line && line.reward_id?.reward_type === "discount");
        if (isGlobalDiscount) {
            if (typeof order?._l10nVeGetFiscalGlobalDiscountAmount !== "function") {
                globalDiscountAmount += Math.abs(
                    Number(line.get_price_without_tax?.() ?? line.price_subtotal ?? 0)
                );
            }
            continue;
        }
        const product = line.product_id || {};
        const tax = line.tax_ids?.[0] || line.get_taxes?.()?.[0];
        const taxAmount = tax?.amount ?? 0;
        let name = product.display_name || product.name || line.full_product_name || "";
        let defaultCode = product.default_code || "";
        if (machineConfig.send_default_code_in_name && defaultCode) {
            name = `[${defaultCode}] ${name}`.trim();
            defaultCode = "";
        }
        const rawUnitExcluded = line.unitPrices?.no_discount_total_excluded;
        let priceUnit;
        if (Number.isFinite(Number(rawUnitExcluded))) {
            priceUnit = Math.abs(Number(rawUnitExcluded));
        } else {
            priceUnit = Math.abs(
                Number(line.get_unit_price?.() ?? line.price_unit) || 0
            );
            const isTaxIncluded = Boolean(
                tax?.price_include ||
                    tax?.price_include_override === "tax_included" ||
                    (!tax?.price_include_override &&
                        pos?.company?.account_price_include === "tax_included")
            );
            if (isTaxIncluded && taxAmount > 0 && (!tax?.amount_type || tax.amount_type === "percent")) {
                priceUnit = priceUnit / (1 + taxAmount / 100);
            }
        }
        const quantity = Math.abs(Number(line.getQuantity?.() ?? line.qty) || 0);
        const discountPercent = Number(line.getDiscount?.() ?? line.discount) || 0;
        let discountAmount = 0;
        if (discountPercent > 0 && line.prices) {
            discountAmount = Math.max(
                0,
                Math.abs(
                    Number(line.prices.no_discount_total_excluded || 0) -
                        Number(line.prices.total_excluded || 0)
                )
            );
        } else if (discountPercent > 0 && typeof line.get_all_prices === "function") {
            const prices = line.get_all_prices();
            discountAmount = Math.max(
                0,
                Math.abs(
                    Number(prices?.priceWithoutTaxBeforeDiscount || 0) -
                        Number(prices?.priceWithoutTax || 0)
                )
            );
        } else if (discountPercent > 0) {
            discountAmount = (priceUnit * quantity * discountPercent) / 100;
        }
        invoiceLines.push({
            tax: l10nVeFiscalSerialPosMapTaxCode(taxAmount),
            tax_percent: taxAmount,
            price_unit: priceUnit,
            quantity,
            default_code: defaultCode,
            name,
            discount: discountPercent,
            discount_amount: discountAmount,
        });
    }
    const paymentLines = (order?.payment_ids || [])
        .filter((payment) => !payment.is_change && payment.payment_method_id?.type !== "pay_later")
        .map((payment) => ({
            amount: Math.abs(Number(payment.getAmount?.() ?? payment.amount) || 0),
            payment_method: l10nVeFiscalSerialPosPaymentCode(payment.payment_method_id),
        }))
        .filter((line) => line.amount > 0);
    const ewalletPayments =
        typeof order?._l10nVeGetEwalletPaymentLines === "function"
            ? order._l10nVeGetEwalletPaymentLines() || []
            : [];
    for (const walletPayment of ewalletPayments) {
        const amount = Math.abs(Number(walletPayment.amount || 0));
        if (!amount) {
            continue;
        }
        paymentLines.push({
            amount,
            payment_method: String(
                walletPayment.payment_method ||
                    order._l10nVeEwalletFiscalPaymentCode?.() ||
                    "24"
            ).padStart(2, "0"),
        });
    }
    if (!paymentLines.length) {
        paymentLines.push({ amount: 0, payment_method: "01" });
    }
    const payload = {
        l10n_ve_print_action: isRefund ? "print_out_refund" : "print_out_invoice",
        company_id: pos.company?.id || false,
        partner_id: {
            name: partner.name || "",
            vat: partner.vat || "",
            address: partner.street || "",
            phone: partner.phone || partner.mobile || "",
        },
        invoice_lines: invoiceLines,
        payment_lines: paymentLines,
        global_discount_amount: globalDiscountAmount,
        flag_21: machineConfig.flag_21,
        flag_50: machineConfig.flag_50,
        use_barcode: machineConfig.use_barcode,
        barcode: false,
        fiscal_machine: machineConfig,
        aditional_lines: [],
        has_cashbox: false,
        use_emulator: machineConfig.use_emulator,
        move_type: isRefund ? "out_refund" : "out_invoice",
        move_id: false,
    };
    if (isRefund) {
        const originLine = (order.lines || []).find((line) => line.refunded_orderline_id);
        const originOrder =
            originLine?.refunded_orderline_id?.order_id ||
            originLine?.refunded_orderline_id?.order ||
            false;
        const originNumber =
            originOrder?.l10n_ve_pos_fiscal_invoice_number ||
            originOrder?.raw?.l10n_ve_pos_fiscal_invoice_number ||
            false;
        if (!originNumber) {
            throw new Error(
                _t(
                    "La devolución requiere el N° fiscal de la factura origen. No está disponible offline."
                )
            );
        }
        const originDate = originOrder?.date_order || originOrder?.creation_date || new Date();
        const dateObj = originDate instanceof Date ? originDate : new Date(originDate);
        const dd = String(dateObj.getDate()).padStart(2, "0");
        const mm = String(dateObj.getMonth() + 1).padStart(2, "0");
        const yyyy = dateObj.getFullYear();
        payload.invoice_affected = {
            number: String(originNumber),
            serial_machine:
                originOrder?.l10n_ve_pos_fiscal_serial ||
                machineConfig.registered_serial ||
                "",
            date: `${dd}/${mm}/${yyyy}`,
        };
    }
    return payload;
}

export function l10nVeFiscalSerialPosSyncMachineCounters(pos, response, order = null) {
    const machine = l10nVeFiscalSerialPosGetFiscalMachine(pos, order);
    if (!machine?.update || !response?.data) {
        return;
    }
    const d = response.data;
    const vals = {};
    const sequence = d.sequence !== undefined && d.sequence !== null ? String(d.sequence) : false;
    if (sequence) {
        const targetOrder = l10nVeFiscalSerialPosResolveOrder(pos, order);
        const isRefund = Boolean(targetOrder?.isRefund);
        if (isRefund) {
            vals.last_credit_note_number = sequence;
        } else {
            vals.last_invoice_number = sequence;
        }
    }
    if (d.serial_machine !== undefined && d.serial_machine !== null && d.serial_machine !== "") {
        vals.registered_serial = String(d.serial_machine);
    }
    const closure =
        d.parsed_post?.DailyClosureCounter ||
        d.daily_closure_counter ||
        false;
    if (closure) {
        vals.daily_closure_counter = String(closure);
    }
    if (Object.keys(vals).length) {
        machine.update(vals);
    }
}

export function l10nVeFiscalSerialPosSyncOrderFiscalFields(order, response) {
    if (!order?.update || !response?.data || typeof order.update !== "function") {
        return;
    }
    const d = response.data;
    const vals = {};
    if (d.sequence !== undefined && d.sequence !== null) {
        vals.l10n_ve_pos_fiscal_invoice_number = String(d.sequence);
    }
    if (d.serial_machine !== undefined && d.serial_machine !== null && d.serial_machine !== "") {
        vals.l10n_ve_pos_fiscal_serial = String(d.serial_machine);
    }
    if (d.mf_reportz !== undefined && d.mf_reportz !== null) {
        vals.l10n_ve_pos_fiscal_report_z = String(d.mf_reportz);
    }
    if (Object.keys(vals).length) {
        order.update(vals);
    }
}

export async function l10nVeFiscalSerialPosExecutePrint({
    pos,
    env,
    orderId,
    order,
    logTag = "[l10n_ve_fiscal_serial_pos]",
}) {
    const fiscalSerial = env.services.l10n_ve_fiscal_serial;
    const connection = env.services.l10n_ve_fiscal_connection;
    const notification = env.services.notification;
    const orm = env.services.orm;
    const ui = env.services.ui;

    if (order && !l10nVeFiscalSerialPosIsFiscalMachine(pos, order)) {
        notification.add(
            _t("El diario del documento no está configurado como máquina fiscal."),
            { type: "danger" }
        );
        return false;
    }
    if (!fiscalSerial || !connection) {
        notification.add(
            _t("El servicio de máquina fiscal no está disponible en el POS."),
            { type: "danger" }
        );
        return false;
    }
    if (!fiscalSerial.isSupported()) {
        notification.add(
            _t(
                "Web Serial no está disponible. Use Chrome o Edge con HTTPS para imprimir fiscalmente desde el POS."
            ),
            { type: "danger" }
        );
        return false;
    }

    const offline = l10nVeFiscalSerialPosIsOffline(pos);
    const hasServerOrder = Boolean(orderId && Number(orderId) > 0);
    const canFetchServerPayload =
        !offline &&
        hasServerOrder &&
        (!order ||
            Boolean(order.finalized) ||
            Boolean(order.raw?.account_move || order.account_move));
    let payload;
    let usedLocalPayload = false;
    if (canFetchServerPayload) {
        try {
            payload = await pos.data.call(
                "pos.order",
                "l10n_ve_fiscal_serial_pos_fiscal_action_payload",
                [[orderId]]
            );
        } catch (error) {
            if (!l10nVeFiscalSerialPosIsConnectivityError(error, pos)) {
                const msg =
                    error?.data?.message ||
                    error?.data?.arguments?.[0] ||
                    error?.message ||
                    _t("No se pudo preparar la impresión fiscal.");
                console.error(`${logTag} Error servidor en impresión fiscal POS:`, error);
                notification.add(msg, { type: "danger" });
                return false;
            }
            console.warn(`${logTag} Payload servidor no disponible, usando local.`, error);
            payload = false;
        }
    }
    if (!payload) {
        if (!l10nVeFiscalSerialPosIsFiscalMachine(pos, order)) {
            notification.add(
                _t("El diario del documento no está configurado como máquina fiscal."),
                { type: "danger" }
            );
            return false;
        }
        try {
            payload = l10nVeFiscalSerialPosBuildLocalPayload(pos, order);
            usedLocalPayload = true;
        } catch (error) {
            notification.add(
                error?.message || _t("No se pudo preparar la impresión fiscal."),
                { type: "danger" }
            );
            return false;
        }
    }

    const printAction = payload?.l10n_ve_print_action || "print_out_invoice";
    const data = { ...payload };
    delete data.l10n_ve_print_action;
    const machineConfig = data.fiscal_machine || {};

    const progressLabel =
        printAction === "reprint"
            ? _t("Reimprimiendo fiscalmente")
            : _t("Imprimiendo fiscalmente");

    let borrowed = false;
    let auditLogger;
    let blocked = false;
    const setProgress = (percent, message) => {
        const pct = Math.max(0, Math.min(100, Math.round(percent)));
        if (blocked) {
            ui.unblock();
            blocked = false;
        }
        ui.block({ message: `${message || progressLabel} ${pct}%` });
        blocked = true;
    };

    try {
        setProgress(0, progressLabel);
        auditLogger = createFiscalSerialAuditLogger(orm, {
            source:
                printAction === "print_out_refund"
                    ? "refund_print"
                    : printAction === "print_debit_note"
                      ? "debit_note"
                      : printAction === "reprint"
                        ? "reprint"
                        : "invoice_print",
            moveId: data.move_id || false,
            machineId: machineConfig.machine_id || false,
        });
        if (!machineConfig.machine_id) {
            throw new Error(
                _t(
                    "El diario de facturación no tiene máquina fiscal configurada."
                )
            );
        }
        await connection.setPrimaryMachine(machineConfig.machine_id);
        const authorized = await TfhkaWebSerialTransport.resolvePort(machineConfig, {
            requestPort: false,
        });
        const needPortPicker = !authorized.port && !connection.state.portOpen;
        if (needPortPicker) {
            notification.add(
                _t("Seleccione la máquina fiscal en el cuadro de puertos del navegador."),
                { type: "warning" }
            );
        }
        const driver = await connection.borrowDriver({
            machine: machineConfig,
            requestPort: needPortPicker,
        });
        borrowed = true;
        auditLogger.attachDriver(driver);
        setProgress(15, progressLabel);
        if (machineConfig.machine_id) {
            const verification = await fiscalSerial.verifyConnectedFiscalMachine(
                driver,
                machineConfig,
                {
                    parseTfhkaS1StatusResponse: fiscalSerial.parseTfhkaS1StatusResponse,
                }
            );
            if (verification.training_mode || verification.emulator_mode) {
                notification.add(verification.message, { type: "warning" });
            }
        }
        setProgress(20, progressLabel);
        const machine = fiscalSerial.createTfhkaFiscalMachine(driver);
        const response = await machine.runAction({
            action: printAction,
            data,
            onProgress: ({ percent, message }) => {
                setProgress(percent, message || progressLabel);
            },
        });
        if (!response?.valid) {
            throw new Error(response?.message || _t("Falló la impresión fiscal."));
        }
        setProgress(95, progressLabel);
        if (order) {
            l10nVeFiscalSerialPosSyncOrderFiscalFields(order, response);
        }
        if (printAction !== "reprint") {
            l10nVeFiscalSerialPosSyncMachineCounters(pos, response, order);
        }
        if (printAction !== "reprint" && !offline && hasServerOrder && !usedLocalPayload) {
            try {
                await pos.data.call(
                    "pos.order",
                    "l10n_ve_fiscal_serial_register_print_result",
                    [[orderId], response]
                );
            } catch (error) {
                console.warn(
                    `${logTag} No se pudo registrar en servidor; queda en la orden local.`,
                    error
                );
            }
        } else if (
            printAction !== "reprint" &&
            !offline &&
            hasServerOrder &&
            usedLocalPayload
        ) {
            try {
                await pos.data.call(
                    "pos.order",
                    "l10n_ve_fiscal_serial_register_print_result",
                    [[orderId], response]
                );
            } catch (error) {
                console.warn(
                    `${logTag} Registro diferido; la orden local conserva los datos fiscales.`,
                    error
                );
            }
        }
        setProgress(100, progressLabel);
        notification.add(
            response.message ||
                (printAction === "reprint"
                    ? _t("Reimpresión fiscal completada.")
                    : usedLocalPayload || offline
                      ? _t("Impresión fiscal completada (modo local/offline).")
                      : _t("Impresión fiscal completada.")),
            { type: "success" }
        );
        return true;
    } catch (error) {
        const msg =
            error?.data?.message ||
            error?.data?.arguments?.[0] ||
            error?.message ||
            String(error || _t("Error en impresión fiscal."));
        console.error(`${logTag} Error impresión fiscal POS:`, error);
        notification.add(msg, { type: "danger" });
        return false;
    } finally {
        if (borrowed) {
            await connection.releaseDriver({ close: false });
        }
        if (auditLogger) {
            try {
                await auditLogger.flush();
            } catch (error) {
                console.warn(`${logTag} Auditoría no enviada (posible offline).`, error);
            }
        }
        if (blocked) {
            ui.unblock();
        }
    }
}
