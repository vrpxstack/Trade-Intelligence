# Source field inventory

## SAP Item-wise Sales (Unicode `.xls`)
Document Type; Party Code; Party Name; Party Type; EMP Code; Manager Name; Sales Employee Code; Sales Employee Name; Branch; Party Order No; SO No; SO Date; PI No; PI Date; DelNo; DelDate; Invoice No; Sales Category; Sales Purpose; SaleType; Invoice Date; Invoice Month; Code; Family; HSNcode; Line Num; Serial/Batch No.; Mfg Date; Exp Date; MRP; Quantity; UOM; Discount; Rate; Additional Discount %; Additional Discount; Amount; CGSTAmt; CGSTRate; SGSTAmt; SGSTRate; IGSTAmt; IGSTRate; Total Amount; Division; AR Credit Memo No & dt; Sales Care ID; Sales Manager Code; Sales Manager Name.

## SAP Export Sales (Unicode `.xls`)
Document; Party Name; Domestic/Export; SaleType; Commercial/Sample; Invoice No; Invoice Date; Mode Of Shipment; Courier; Consignment No.; Currency; Rate; Taxable; Total Discount; Freight Charges; GST; Invoice Value; City; State; Sales Emp Code; Sales Emp Name; Branch Name; Bill To Customer; Bill To Address; Ship To Customer; Ship To Address; AR Credit Memo No & dt; Transporter Name; LR No; LR Date; Mode of Transport; Driver Name; Vehicle No; gate outward date; gate outward no.

## EDIS Shipping Bills (`.xlsx`)
The supplied workbook has a blank first row and headers on the second row. The importer auto-detects the header row.
AD code; IE Code; Export Agency; Port Code; Form No; Shipping Bill No; Shipping Bill Date; Leo Date; Invoice No; Fob Currency Code; Export Bill Value; Export Type; Due Date; Invoice Date(DD-MON-YYYY); Commercial Invoice No; Account number For charges; Buyer Name; Buyer Address; Buyer Country Code; Consignee Name; Consignee Country Code; Origin of Goods; Port of Destination; Tenor as per Invoice; Commodity Description; Shipping Company Name; Bl AWB LR RR No; Vessel Name; BL Date (Onboard Date DD-MON-YYYY); Invoice amount getting realised; Remittance Ref number; Inward Amount to be used; Conversion rate; Remittance amount getting utilised; Full Realisation Flag; Reduction category; Remarks (Non mandatory); Shipping Bill Pk; Remarks; Shipping Bill Fail Pk; Lodgement Fail Pk.

## IRM Report (`.xlsx`)
Reference No; Remittance Date; Currency; Amount; OutstandingAmount; Available Amount; Remitters Name; Remittance Type.

## ICICI Utilization Report (`.xlsx`)
S.No; TRRACS #; Remittance Amount; Remittance Utilized; Remittance Pending; Remittance Date; Export Type; Ad Bill No; Shipping Bill #; Shipping Bill Date; Invoice No; Invoice Serial No; Port Code; Form #; Ad Code; IE Code; Ebrc #; Account No; Realized Amount; banking Charges; Realization Date; Realized CurrencyCode; Realization Status; Remitter Name; Remitter Country; Process Flag.

## Relationship rule
Invoices and IRMs are many-to-many. One IRM may be allocated to multiple invoices, and one invoice may be allocated from multiple IRMs. Manual allocations and bank utilization records are stored separately.
