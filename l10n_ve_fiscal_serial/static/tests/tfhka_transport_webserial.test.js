import { describe, expect, test } from "@odoo/hoot";

import { TfhkaWebSerialTransport } from "@l10n_ve_fiscal_serial/fiscal_serial/tfhka_transport_webserial";

function mockPort(info = {}) {
    return {
        getInfo() {
            return info;
        },
    };
}

const COM_MACHINE_1 = {
    id: 1,
    name: "SRP812 (Z1F0009162)",
    registered_serial: "Z1F0009162",
    serial_port: "Web Serial",
    webserial_usb_vendor_id: 0,
    webserial_usb_product_id: 0,
    webserial_usb_serial_number: "",
};

const COM_MACHINE_2 = {
    id: 2,
    name: "SRP812 (Z1F0009999)",
    registered_serial: "Z1F0009999",
    serial_port: "Web Serial",
    webserial_usb_vendor_id: 0,
    webserial_usb_product_id: 0,
    webserial_usb_serial_number: "",
};

const USB_MACHINE_A = {
    id: 10,
    name: "HKA 80 Caja 1",
    registered_serial: "Z1F0001111",
    serial_port: "USB:0403-6001",
    webserial_usb_vendor_id: 0x0403,
    webserial_usb_product_id: 0x6001,
    webserial_usb_serial_number: "",
};

const USB_MACHINE_B = {
    id: 20,
    name: "HKA 80 Caja 2",
    registered_serial: "Z1F0002222",
    serial_port: "USB:067b-2303",
    webserial_usb_vendor_id: 0x067b,
    webserial_usb_product_id: 0x2303,
    webserial_usb_serial_number: "",
};

describe("TfhkaWebSerialTransport port & machine matching", () => {
    test("matchPortToMachine prefers non-USB COM port and rejects multi-USB ambiguity", () => {
        const usbPort = mockPort({ usbVendorId: 0x0403, usbProductId: 0x6001 });
        const otherUsbPort = mockPort({ usbVendorId: 0x1a86, usbProductId: 0x7523 });
        const comPort = mockPort({});

        expect(
            TfhkaWebSerialTransport.matchPortToMachine([usbPort, comPort], COM_MACHINE_1, {
                strict: true,
            })
        ).toBe(null);
        expect(
            TfhkaWebSerialTransport.matchPortToMachine([usbPort, comPort], COM_MACHINE_1, {
                strict: false,
            })
        ).toBe(comPort);
        expect(
            TfhkaWebSerialTransport.matchPortToMachine([usbPort, otherUsbPort], COM_MACHINE_1, {
                strict: false,
            })
        ).toBe(null);
        expect(
            TfhkaWebSerialTransport.matchPortToMachine([usbPort], COM_MACHINE_1, {
                strict: false,
            })
        ).toBe(usbPort);
    });

    test("filterAuthorizedMachines authorizes sole COM1 machine without USB VID/PID", () => {
        const comPort = mockPort({});
        const authorized = TfhkaWebSerialTransport.filterAuthorizedMachines(
            [COM_MACHINE_1],
            [comPort]
        );
        expect(authorized).toEqual([COM_MACHINE_1]);
    });

    test("filterAuthorizedMachines allows sole USB machine when 1 port exists", () => {
        const otherUsbPort = mockPort({ usbVendorId: 0x1a86, usbProductId: 0x7523 });
        const secondUsbPort = mockPort({ usbVendorId: 0x10c4, usbProductId: 0xea60 });

        expect(
            TfhkaWebSerialTransport.filterAuthorizedMachines([USB_MACHINE_A], [otherUsbPort])
        ).toEqual([USB_MACHINE_A]);
        expect(
            TfhkaWebSerialTransport.filterAuthorizedMachines(
                [USB_MACHINE_A],
                [otherUsbPort, secondUsbPort]
            )
        ).toEqual([]);
    });

    test("filterAuthorizedMachines preserves strict multi-machine USB isolation", () => {
        const portA = mockPort({ usbVendorId: 0x0403, usbProductId: 0x6001 });
        const portB = mockPort({ usbVendorId: 0x067b, usbProductId: 0x2303 });
        const unrelatedPort = mockPort({ usbVendorId: 0x2341, usbProductId: 0x0043 });

        expect(
            TfhkaWebSerialTransport.filterAuthorizedMachines(
                [USB_MACHINE_A, USB_MACHINE_B],
                [portA]
            )
        ).toEqual([USB_MACHINE_A]);

        expect(
            TfhkaWebSerialTransport.filterAuthorizedMachines(
                [USB_MACHINE_A, USB_MACHINE_B],
                [portA, portB]
            )
        ).toEqual([USB_MACHINE_A, USB_MACHINE_B]);

        expect(
            TfhkaWebSerialTransport.filterAuthorizedMachines(
                [USB_MACHINE_A, USB_MACHINE_B],
                [unrelatedPort],
                { preferredMachineId: USB_MACHINE_A.id }
            )
        ).toEqual([]);
    });

    test("filterAuthorizedMachines disambiguates multi-machine COM1 safely", () => {
        const comPort = mockPort({});

        expect(
            TfhkaWebSerialTransport.filterAuthorizedMachines(
                [COM_MACHINE_1, COM_MACHINE_2],
                [comPort]
            )
        ).toEqual([]);

        expect(
            TfhkaWebSerialTransport.filterAuthorizedMachines(
                [COM_MACHINE_1, COM_MACHINE_2],
                [comPort],
                { preferredMachineId: COM_MACHINE_1.id }
            )
        ).toEqual([COM_MACHINE_1]);

        expect(
            TfhkaWebSerialTransport.filterAuthorizedMachines(
                [COM_MACHINE_1, COM_MACHINE_2],
                [comPort],
                { connectedSerial: "z1f0009999" }
            )
        ).toEqual([COM_MACHINE_2]);

        expect(
            TfhkaWebSerialTransport.filterAuthorizedMachines(
                [COM_MACHINE_1, COM_MACHINE_2],
                [comPort],
                { openMachineId: COM_MACHINE_2.id }
            )
        ).toEqual([COM_MACHINE_2]);
    });

    test("filterAuthorizedMachines handles mixed COM + USB company safely", () => {
        const comPort = mockPort({});
        const portB = mockPort({ usbVendorId: 0x067b, usbProductId: 0x2303 });

        expect(
            TfhkaWebSerialTransport.filterAuthorizedMachines(
                [COM_MACHINE_1, USB_MACHINE_B],
                [comPort]
            )
        ).toEqual([COM_MACHINE_1]);

        expect(
            TfhkaWebSerialTransport.filterAuthorizedMachines(
                [COM_MACHINE_1, USB_MACHINE_B],
                [portB]
            )
        ).toEqual([USB_MACHINE_B]);

        expect(
            TfhkaWebSerialTransport.filterAuthorizedMachines(
                [COM_MACHINE_1, USB_MACHINE_B],
                [comPort, portB]
            )
        ).toEqual([USB_MACHINE_B, COM_MACHINE_1]);

        expect(
            TfhkaWebSerialTransport.filterAuthorizedMachines(
                [COM_MACHINE_1, COM_MACHINE_2, USB_MACHINE_B],
                [comPort, portB],
                { preferredMachineId: COM_MACHINE_1.id }
            )
        ).toEqual([USB_MACHINE_B, COM_MACHINE_1]);

        expect(
            TfhkaWebSerialTransport.filterAuthorizedMachines(
                [COM_MACHINE_1, USB_MACHINE_B],
                [portB],
                { openMachineId: COM_MACHINE_1.id }
            )
        ).toEqual([USB_MACHINE_B, COM_MACHINE_1]);
    });

    test("resolveSelectableMachines falls back safely for POS close popup", () => {
        const stalePreferred = { ...COM_MACHINE_1, serial_port: "OLD" };
        const freshListed = { ...COM_MACHINE_1, serial_port: "Web Serial" };

        expect(
            TfhkaWebSerialTransport.resolveSelectableMachines({
                authorizedMachines: [USB_MACHINE_A],
                allMachines: [USB_MACHINE_A, USB_MACHINE_B],
                preferredMachine: USB_MACHINE_B,
            })
        ).toEqual([USB_MACHINE_A]);

        expect(
            TfhkaWebSerialTransport.resolveSelectableMachines({
                authorizedMachines: [],
                allMachines: [freshListed, COM_MACHINE_2],
                preferredMachine: stalePreferred,
            })
        ).toEqual([freshListed]);

        expect(
            TfhkaWebSerialTransport.resolveSelectableMachines({
                authorizedMachines: [],
                allMachines: [COM_MACHINE_1, COM_MACHINE_2],
                openMachine: COM_MACHINE_2,
                preferredMachine: COM_MACHINE_1,
            })
        ).toEqual([COM_MACHINE_2]);

        expect(
            TfhkaWebSerialTransport.resolveSelectableMachines({
                authorizedMachines: [],
                allMachines: [COM_MACHINE_1],
            })
        ).toEqual([COM_MACHINE_1]);

        expect(
            TfhkaWebSerialTransport.resolveSelectableMachines({
                authorizedMachines: [],
                allMachines: [COM_MACHINE_1, COM_MACHINE_2],
            })
        ).toEqual([]);
    });
});
